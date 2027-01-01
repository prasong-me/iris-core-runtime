from __future__ import annotations
from uuid import uuid4
from typing import Any
import traceback
from iris.registry import Registry
from iris.runtime.executor import Runtime
from iris.runtime.workspace import WorkspaceManager
from iris.backend.evidence import EvidenceStore

class PermissionDenied(Exception):
    """Raised when the caller has not granted every permission required by a tool."""

class CoreController:
    """Single orchestration point for discovery, routing, permissions and runtime work."""
    def __init__(self, registry: Registry, runtime: Runtime,
                 workspaces: WorkspaceManager, evidence: EvidenceStore):
        self.registry = registry
        self.runtime = runtime
        self.workspaces = workspaces
        self.evidence = evidence

    def _event(self, task_id: str, name: str, **details: Any) -> str:
        return self.evidence.event(task_id, name, details)

    def discover(self) -> dict[str, Any]:
        """Report declared, bound, configured and callable capability states.

        A manifest declaration is not treated as proof that an integration can
        execute. Configuration requirements are evaluated without exposing
        secret values, and the existing Registry/Runtime remain authoritative.
        """
        import os

        declared = self.registry.capabilities()
        runtime_handlers = set(self.runtime.capabilities())
        tools_by_id = {tool["id"]: tool for tool in declared["tools"]}
        for tool in declared["tools"]:
            handler_bound = tool["id"] in runtime_handlers
            required_env = tool.get("requires_env", [])
            missing_config = [
                key for key in required_env
                if not isinstance(key, str) or not os.getenv(key, "").strip()
            ]
            config_ready = not missing_config
            adapter = self.runtime.adapter_details(tool["id"])
            tool["adapter"] = adapter
            tool["declaration_status"] = "DECLARED"
            tool["handler_status"] = "BOUND" if handler_bound else "UNBOUND"
            tool["configuration_status"] = "READY" if config_ready else "MISSING_CONFIGURATION"
            tool["missing_configuration"] = missing_config
            tool["runtime_available"] = handler_bound
            external_dependency = bool(tool.get("external_dependency"))
            tool["connectivity_status"] = "NOT_CHECKED" if external_dependency else "LOCAL"
            tool["callable"] = handler_bound and config_ready and not external_dependency
            tool["capability_status"] = (
                "CONFIGURED_NOT_VERIFIED" if handler_bound and config_ready and external_dependency else
                "CALLABLE" if tool["callable"] else
                "CONFIGURATION_REQUIRED" if handler_bound else
                "HANDLER_NOT_BOUND"
            )
        declared["runtime_handlers"] = sorted(runtime_handlers)
        declared["unbound_tools"] = sorted(
            tool["id"] for tool in declared["tools"] if tool["handler_status"] == "UNBOUND"
        )
        declared["callable_tools"] = sorted(
            tool["id"] for tool in declared["tools"] if tool["callable"]
        )
        declared["integration_readiness"] = {
            "mcp_stdio_transport": "IMPLEMENTED",
            "mcp_http_transport": "NOT_IMPLEMENTED",
            "mcp_permission_configuration": "READY" if os.getenv("IRIS_MCP_PERMISSIONS", "").strip() else "EMPTY_FAIL_CLOSED",
            "provider_adapter_contract": "IMPLEMENTED",
            "openai_adapter_binding": "BOUND",
            "ai_provider_dispatch": "CONFIGURED_NOT_LIVE_VERIFIED" if os.getenv("IRIS_OPENAI_API_KEY", "").strip() and os.getenv("IRIS_OPENAI_MODEL", "").strip() else "MISSING_CONFIGURATION",
            "python_allowlisted_module_runtime": "IMPLEMENTED",
            "python_arbitrary_source_execution": "NOT_IMPLEMENTED",
            "tool_count": len(tools_by_id),
        }
        return declared

    def run_task(self, skill_id: str, payload: dict[str, Any],
                 requested_permissions: list[str]) -> dict[str, Any]:
        task_id = f"task_{uuid4().hex}"
        self._event(task_id, "TASK_ACCEPTED", skill_id=skill_id)
        try:
            capabilities = self.discover()
            self._event(task_id, "CAPABILITY_DISCOVERY", skill_id=skill_id,
                        skills=[x["id"] for x in capabilities["skills"]],
                        tools=[x["id"] for x in capabilities["tools"]],
                        runtime_handlers=capabilities["runtime_handlers"])

            skill = self.registry.skills.get(skill_id)
            if not skill:
                raise KeyError(f"Unknown skill: {skill_id}")
            tool_id = skill["tool_id"]
            tool = self.registry.tools.get(tool_id)
            if not tool:
                raise KeyError(f"Skill references unknown tool: {tool_id}")
            self._event(task_id, "ROUTE_SELECTION", skill_id=skill_id, tool_id=tool_id,
                        runtime_available=tool_id in self.runtime.handlers)
            if tool_id not in self.runtime.handlers:
                raise KeyError(f"No runtime handler registered for tool: {tool_id}")

            required = set(tool.get("permissions", []))
            granted = set(requested_permissions or [])
            missing = required - granted
            self._event(task_id, "PERMISSION_CHECK", required=sorted(required),
                        granted=sorted(granted), missing=sorted(missing), passed=not missing)
            if missing:
                raise PermissionDenied("Missing permissions: " + ", ".join(sorted(missing)))

            workspace = self.workspaces.for_task(task_id)
            self._event(task_id, "WORKSPACE_CREATED", workspace=workspace.name)
            self._event(task_id, "EXECUTION_STARTED", tool_id=tool_id)
            output = self.runtime.execute(tool_id, payload, workspace)
            command_failed = tool_id == "command_exec" and (
                output.get("timed_out") is True or output.get("returncode") != 0
            )
            result_status = "failed" if command_failed else "succeeded"
            evidence_id = self.evidence.record({
                "record_type": "task_result", "task_id": task_id,
                "skill_id": skill_id, "tool_id": tool_id,
                "input": payload, "output": output,
                "workspace": str(workspace), "status": result_status,
            })
            self._event(task_id, "EXECUTION_FAILED" if command_failed else "EXECUTION_SUCCEEDED", tool_id=tool_id,
                        result_evidence_id=evidence_id)
            self._event(task_id, "TASK_DELIVERED", result_evidence_id=evidence_id)
            return {
                "task_id": task_id, "status": result_status,
                "skill_id": skill_id, "tool_id": tool_id,
                "output": output, "evidence_id": evidence_id,
            }
        except Exception as exc:
            error_code = (
                "PERMISSION_DENIED" if isinstance(exc, PermissionDenied) else
                "NOT_FOUND" if isinstance(exc, KeyError) else
                "EXECUTION_FAILED"
            )
            self._event(task_id, "TASK_FAILED", error_code=error_code,
                        error_type=type(exc).__name__, error_message=str(exc),
                        error_origin="core_or_runtime", traceback=traceback.format_exc())
            self.evidence.record({
                "record_type": "task_failure", "task_id": task_id,
                "status": "failed", "error_code": error_code,
                "error_type": type(exc).__name__, "error_message": str(exc),
                "error_origin": "core_or_runtime",
            })
            raise
