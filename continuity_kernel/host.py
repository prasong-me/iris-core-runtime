"""Adapters that let Continuity Kernel coordinate the existing IRIS tool catalog."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .contracts import ActionResult, ContextSnapshot, ToolDescriptor, VerificationResult, WorkItem
from .orchestrator import ContinuityKernel
from .state import get_checkpoint_ledger
from iris_core_runtime.security import jailed_path


READ_ONLY_TOOLS = {
    "iris_ping",
    "iris_state",
    "iris_summaries",
    "iris_behavior_report",
    "iris_news_read",
    "resume_load",
    "resume_locate",
    "resume_reconstruct",
}


class IRISContextProvider:
    def __init__(self, tool_context, catalog):
        self.tool_context = tool_context
        self.catalog = catalog

    def inspect(self, work_item: WorkItem) -> ContextSnapshot:
        workspace = self.tool_context.resolve_scope(work_item.scope_id)
        return ContextSnapshot(
            source="iris_core_runtime.ToolContext + server-owned ToolSpec catalog",
            state={
                "scope_id": work_item.scope_id,
                "workspace_resolved": str(workspace),
                "available_tool_count": len(self.catalog),
            },
            dependencies=("iris_core_runtime.tools", "iris_core_runtime.security"),
            permissions=(
                ("iris:read", "iris:write")
                if work_item.authorized is True
                and os.getenv("CK_MUTATIONS_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
                else ("iris:read",)
            ),
            unknowns=("Independent verification adapter is not configured.",),
            evidence=[{
                "class": "SOURCE_VERIFIED",
                "source": "iris_core_runtime.tools.build_catalog",
                "detail": "Tool catalog was supplied by the existing IRIS runtime.",
            }],
        )


class IRISToolRegistry:
    def __init__(self, catalog):
        self.catalog = catalog

    def discover(self, work_item: WorkItem, context: ContextSnapshot):
        spec = self.catalog.get(work_item.requested_tool)
        if spec is None:
            return ()
        mutating = spec.name not in READ_ONLY_TOOLS
        return (ToolDescriptor(
            name=spec.name,
            description=spec.description,
            operations=("call",),
            mutating=mutating,
            required_permission="iris:write" if mutating else "iris:read",
            target_types=("iris-tool",),
        ),)


class IRISToolExecutor:
    def __init__(self, tool_context, catalog):
        self.tool_context = tool_context
        self.catalog = catalog

    def execute(self, tool: ToolDescriptor, work_item: WorkItem) -> ActionResult:
        if tool.mutating and os.getenv("CK_MUTATIONS_ENABLED", "false").strip().lower() not in {"1", "true", "yes", "on"}:
            return ActionResult(
                status="BLOCKED_PERMISSION",
                tool_name=tool.name,
                target=work_item.target,
                operation=work_item.operation,
                error="CK_MUTATIONS_DISABLED_BY_SERVER_POLICY",
            )
        spec = self.catalog.get(tool.name)
        if spec is None:
            return ActionResult(status="BLOCKED_TOOL_UNAVAILABLE", error="IRIS_TOOL_NOT_FOUND")
        try:
            arguments = dict(work_item.arguments)
            # Preserve the existing scope jail: the inner handler must not use
            # a different scope from the server-selected CK store.
            if "scope_id" in arguments and arguments["scope_id"] != work_item.scope_id:
                return ActionResult(status="BLOCKED_PERMISSION", tool_name=tool.name,
                                    error="CK_TOOL_SCOPE_MISMATCH")
            if "scope_id" in spec.input_schema.get("properties", {}):
                arguments["scope_id"] = work_item.scope_id
            data = spec.handler(self.tool_context, arguments)
            return ActionResult(
                status="SUCCESS",
                tool_name=tool.name,
                target=work_item.target,
                operation=work_item.operation,
                data=data,
                evidence=[{
                    "class": "OBSERVED",
                    "source": "IRISToolExecutor -> ToolSpec.handler",
                    "detail": "The registered IRIS handler returned without raising an exception.",
                }],
            )
        except Exception as exc:
            return ActionResult(
                status="FAILED",
                tool_name=tool.name,
                target=work_item.target,
                operation=work_item.operation,
                error=f"{type(exc).__name__}: {exc}",
            )


class IndependentVerifierUnavailable:
    """Fail closed until a separate verifier service/person is connected."""
    def verify(self, work_item: WorkItem, action: ActionResult, context: ContextSnapshot):
        return VerificationResult(
            status="NOT_CONFIGURED",
            verified=False,
            independent=False,
            limitations=["No separate independent verification service is connected; execution is not marked verified."],
        )


def build_kernel(tool_context, catalog, workspace: Path, scope_id: str = "default") -> ContinuityKernel:
    state_root = jailed_path(workspace, "continuity-kernel")
    state_root.mkdir(parents=True, exist_ok=True)
    return ContinuityKernel(
        context_provider=IRISContextProvider(tool_context, catalog),
        tool_registry=IRISToolRegistry(catalog),
        executor=IRISToolExecutor(tool_context, catalog),
        verifier=IndependentVerifierUnavailable(),
        state_store=get_checkpoint_ledger(state_root, scope_id),
    )
