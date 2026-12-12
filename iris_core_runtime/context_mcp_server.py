from __future__ import annotations

import hmac
import os
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse

from .context_store import ContextStore, ContextStoreError

mcp = FastMCP("IRIS Persistent User Context")
_store: ContextStore | None = None


def _store() -> ContextStore:
    global _store
    if _store is None:
        _store = ContextStore()
        _store.initialize()
    return _store


@mcp.tool()
def context_read(limit: int = 100) -> dict[str, Any]:
    """Read the user's saved context grouped by stable facts, preferences, active projects, decisions and dislikes. Call at the start of a new conversation."""
    return _store().read_context(limit=limit)


@mcp.tool()
def context_upsert(category: str, title: str, content: str, source: str,
                   source_evidence: str, user_confirmed: bool, item_id: str | None = None,
                   sensitive_data: bool = False, sensitive_storage_confirmed: bool = False) -> dict[str, Any]:
    """Save or update only user-confirmed context. Source and supporting evidence are mandatory. Secrets and credentials are rejected."""
    return _store().upsert(category=category, title=title, content=content, source=source,
                           source_evidence=source_evidence, user_confirmed=user_confirmed, item_id=item_id,
                           sensitive_data=sensitive_data, sensitive_storage_confirmed=sensitive_storage_confirmed)


@mcp.tool()
def context_search(query: str, category: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Search saved context for this authenticated user only."""
    results = _store().search(query=query, category=category, limit=limit)
    return {"count": len(results), "results": results}


@mcp.tool()
def context_delete(item_id: str, source: str, explicit_confirmation: bool) -> dict[str, Any]:
    """Permanently delete one context item. Requires explicit_confirmation=true and records a deletion audit event."""
    return _store().delete(item_id, source=source, explicit_confirmation=explicit_confirmation)


class BearerAuthMiddleware:
    """Fail-closed authentication for every MCP HTTP request except health."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path in {"/healthz", "/health"}:
            await self.app(scope, receive, send)
            return
        expected = os.getenv("IRIS_CONTEXT_MCP_TOKEN", "")
        if len(expected) < 32:
            response = JSONResponse({"detail": "MCP bearer token is not configured"}, status_code=503)
            await response(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        supplied_header = headers.get(b"authorization", b"").decode("latin-1")
        scheme, _, supplied = supplied_header.partition(" ")
        if scheme.lower() != "bearer" or not supplied or not hmac.compare_digest(supplied, expected):
            response = JSONResponse({"detail": "Unauthorized"}, status_code=401)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def create_app():
    app = mcp.streamable_http_app()

    async def health(_request):
        try:
            store = _store()
            workflow_store = _workflow_store()
            with store._connect() as conn:
                if store.backend == "postgres":
                    conn.execute("SELECT 1")
                else:
                    conn.execute("SELECT 1")
            with workflow_store._connect() as conn:
                conn.execute("SELECT 1")
            return JSONResponse({"status": "ok", "storage": store.backend, "workflow_storage": workflow_store.backend, "persistent": store.backend == "postgres" and workflow_store.backend == "postgres"})
        except Exception as exc:
            return JSONResponse({"status": "error", "reason": type(exc).__name__}, status_code=503)

    from starlette.routing import Route
    app.router.routes.append(Route("/healthz", health, methods=["GET"]))
    return BearerAuthMiddleware(app)


app = create_app()


def main() -> None:
    host = os.getenv("IRIS_MCP_HOST", "0.0.0.0")
    port = int(os.getenv("PORT", os.getenv("IRIS_MCP_PORT", "8001")))
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()


from .workflow_store import WorkflowStore, WorkflowError

_workflows: WorkflowStore | None = None


def _workflow_store() -> WorkflowStore:
    global _workflows
    if _workflows is None:
        _workflows = WorkflowStore()
        _workflows.initialize()
    return _workflows


def _workflow_result(operation):
    try:
        return {"status": "ok", "result": operation()}
    except WorkflowError as exc:
        return {"status": "blocked", "reason": str(exc)}


@mcp.tool()
def workflow_read(workflow_id: str = "IRIS-FLOW-2-GLOBAL-CONTROLLER") -> dict[str, Any]:
    """Read the latest version of the user's workflow and the evidence state of its architecture and steps."""
    return _workflow_result(lambda: _workflow_store().read(workflow_id))


@mcp.tool()
def workflow_upsert(workflow_id: str, title: str, steps: list[dict[str, Any]], source: str,
                    source_evidence: str, user_confirmed: bool) -> dict[str, Any]:
    """Create a new immutable workflow version from exactly eight fully specified, source-backed, user-confirmed ordered steps."""
    return _workflow_result(lambda: _workflow_store().upsert(
        workflow_id=workflow_id, title=title, steps=steps, source=source,
        source_evidence=source_evidence, user_confirmed=user_confirmed))


@mcp.tool()
def workflow_activate(workflow_id: str, version: int, source: str,
                      explicit_confirmation: bool) -> dict[str, Any]:
    """Activate a complete eight-step workflow version only after explicit user confirmation."""
    return _workflow_result(lambda: _workflow_store().activate(
        workflow_id, version, source=source, explicit_confirmation=explicit_confirmation))


@mcp.tool()
def workflow_start(workflow_id: str = "IRIS-USER-WORKFLOW",
                   source: str = "user-command") -> dict[str, Any]:
    """Start only an explicitly activated, complete, ordered eight-step workflow."""
    return _workflow_result(lambda: _workflow_store().start(workflow_id, source=source))


@mcp.tool()
def workflow_advance(run_id: str, step_no: int, result: dict[str, Any], source: str,
                     prerequisites_met: bool, explicit_skip: bool = False,
                     skip_reason: str | None = None) -> dict[str, Any]:
    """Advance only the current step after its prerequisites are met. An explicit skip requires a reason and is audited."""
    return _workflow_result(lambda: _workflow_store().advance(
        run_id, step_no, result, source=source, prerequisites_met=prerequisites_met,
        explicit_skip=explicit_skip, skip_reason=skip_reason))


@mcp.tool()
def workflow_run_events(run_id: str) -> dict[str, Any]:
    """Read the append-only event history for one workflow run."""
    return _workflow_result(lambda: _workflow_store().run_events(run_id))
