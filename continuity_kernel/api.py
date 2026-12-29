"""Namespaced HTTP and MCP surface for Continuity Kernel."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from iris_core_runtime.errors import RuntimeGuardError

from .host import build_kernel
from .state import get_checkpoint_ledger


def create_continuity_app(tool_context, iris_catalog, oauth_store, workspace: Path) -> FastAPI:
    ck = FastAPI(title="Continuity Kernel")
    def kernel_for_scope(scope_id: str = "default"):
        scoped_workspace = tool_context.resolve_scope(scope_id)
        return build_kernel(tool_context, iris_catalog, scoped_workspace, scope_id)

    ck.state.kernel = kernel_for_scope("default")
    ck.state.kernel_for_scope = kernel_for_scope

    def require_auth(request: Request) -> None:
        if not oauth_store.verify_bearer(request.headers.get("authorization")):
            raise HTTPException(status_code=401, detail="OAuth bearer token required")

    def tool_definitions():
        return [
            {
                "name": "ck_status",
                "description": "Read Continuity Kernel status, checkpoint-chain integrity, and registered IRIS capability names.",
                "inputSchema": {"type": "object", "properties": {"scope_id": {"type": "string", "default": "default"}}},
            },
            {
                "name": "ck_run",
                "description": "Run one registered IRIS capability through the seven-layer Continuity Kernel. Mutating capabilities require authorized=true and the server-side CK_MUTATIONS_ENABLED policy.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "instruction": {"type": "string", "minLength": 1, "maxLength": 4000},
                        "tool_name": {"type": "string", "minLength": 1},
                        "arguments": {"type": "object"},
                        "scope_id": {"type": "string", "default": "default"},
                        "authorized": {"type": "boolean", "default": False},
                    },
                    "required": ["instruction", "tool_name", "arguments"],
                },
            },
            {
                "name": "ck_checkpoints",
                "description": "Read verified checkpoints, or recover an exact record using its receipt or known work ID without executing work.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"scope_id": {"type": "string", "default": "default"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                    "work_id": {"type": "string", "minLength": 1, "maxLength": 160, "description": "Known work ID in the selected scope; read only, never dispatch."},
                    "receipt": {"type": "object", "properties": {"scope_id": {"type": "string"}, "work_id": {"type": "string"}, "sequence": {"type": "integer", "minimum": 1}, "entry_hash": {"type": "string"}}, "required": ["scope_id", "work_id", "sequence", "entry_hash"]}},
                },
            },
        ]

    def status_payload(scope_id: str = "default"):
        store = None
        try:
            store = get_checkpoint_ledger(tool_context.resolve_scope(scope_id) / "continuity-kernel", scope_id)
            state = store.read_recent(1)
            chain_valid = state["valid"]
            checkpoint_count = state["count"]
            chain_error = None
        except (ValueError, json.JSONDecodeError, RuntimeGuardError) as exc:
            chain_valid = False
            checkpoint_count = None
            chain_error = str(exc)
        return {
            "service": "continuity-kernel",
            "status": "ready" if chain_valid else "degraded",
            "architecture": "seven-layer",
            "host": "iris-core-runtime",
            "scope_id": scope_id,
            "checkpoint_store": getattr(store, "backend", "unknown"),
            "checkpoint_chain_valid": chain_valid,
            "checkpoint_count": checkpoint_count,
            "checkpoint_error": chain_error,
            "independent_verifier": "NOT_CONFIGURED",
            "mutation_policy": (
                "ENABLED_WITH_REQUEST_FLAG_ONLY"
                if os.getenv("CK_MUTATIONS_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
                else "DISABLED"
            ),
            "registered_iris_tools": sorted(iris_catalog.keys()),
        }

    def call_tool(name: str, arguments: dict[str, Any]):
        if name == "ck_status":
            return status_payload(arguments.get("scope_id", "default"))
        if name == "ck_checkpoints":
            scope_id = arguments.get("scope_id", "default")
            scoped_workspace = tool_context.resolve_scope(scope_id)
            store = get_checkpoint_ledger(scoped_workspace / "continuity-kernel", scope_id)
            if "receipt" in arguments and "work_id" in arguments:
                raise ValueError("CK_CHECKPOINT_SELECTOR_CONFLICT")
            if "receipt" in arguments:
                return store.read_checkpoint(arguments["receipt"])
            if "work_id" in arguments:
                return store.read_work_checkpoint(arguments["work_id"])
            return store.read_recent(arguments.get("limit", 20))
        if name == "ck_run":
            required = ("instruction", "tool_name", "arguments")
            missing = [key for key in required if key not in arguments]
            if missing:
                raise ValueError("CK_ARGUMENTS_REQUIRED:" + ",".join(missing))
            authorized = arguments.get("authorized", False)
            if not isinstance(authorized, bool):
                raise ValueError("CK_AUTHORIZED_MUST_BE_BOOLEAN")
            scope_id = arguments.get("scope_id", "default")
            result = kernel_for_scope(scope_id).run(
                arguments["instruction"],
                tool_name=arguments["tool_name"],
                arguments=arguments["arguments"],
                scope_id=scope_id,
                authorized=authorized,
            )
            return result.to_dict()
        raise KeyError(f"Unknown Continuity Kernel tool: {name}")

    @ck.get("/health")
    async def health(request: Request):
        require_auth(request)
        return status_payload()

    @ck.get("/tools")
    async def list_tools(request: Request):
        require_auth(request)
        return {"service": "continuity-kernel", "tools": tool_definitions()}

    @ck.get("/mcp")
    async def mcp_get(request: Request):
        require_auth(request)
        return {"status": "ok", "transport": "streamable-http", "server": "continuity-kernel"}

    @ck.post("/mcp")
    async def mcp_post(request_obj: Request):
        require_auth(request_obj)
        request = await request_obj.json()
        req_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params") or {}
        session_id = request_obj.headers.get("mcp-session-id") or "continuity-kernel-session"
        if method.startswith("notifications/"):
            return Response(status_code=202, headers={"Mcp-Session-Id": session_id})
        if method == "ping":
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}}, headers={"Mcp-Session-Id": session_id})
        if method == "initialize":
            return JSONResponse({
                "jsonrpc": "2.0", "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "continuity-kernel", "version": "0.1.0"},
                    "capabilities": {"tools": {"listChanged": False}},
                },
            }, headers={"Mcp-Session-Id": session_id})
        if method == "tools/list":
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"tools": tool_definitions()}}, headers={"Mcp-Session-Id": session_id})
        if method == "tools/call":
            name = (params.get("name") or "").strip()
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Tool arguments must be an object"}}, headers={"Mcp-Session-Id": session_id})
            try:
                result = call_tool(name, arguments)
            except KeyError as exc:
                return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(exc)}}, headers={"Mcp-Session-Id": session_id})
            except Exception as exc:
                return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32603, "message": f"{type(exc).__name__}: {exc}"}}, headers={"Mcp-Session-Id": session_id})
            return JSONResponse({
                "jsonrpc": "2.0", "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]},
            }, headers={"Mcp-Session-Id": session_id})
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}}, headers={"Mcp-Session-Id": session_id})

    return ck
