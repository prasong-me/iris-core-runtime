from __future__ import annotations

import hmac
import os
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse

from .context_store import ContextStore, ContextStoreError
from .task_store import TaskStore, TaskStoreError

mcp = FastMCP("IRIS Persistent User Context")
_store: ContextStore | None = None
_tasks: TaskStore | None = None


def _task_store() -> TaskStore:
    global _tasks
    if _tasks is None:
        _tasks = TaskStore()
        _tasks.initialize()
    return _tasks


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
            task_store = _task_store()
            with store._connect() as conn:
                if store.backend == "postgres":
                    conn.execute("SELECT 1")
                else:
                    conn.execute("SELECT 1")
            with workflow_store._connect() as conn:
                conn.execute("SELECT 1")
            with task_store._connect() as conn:
                conn.execute("SELECT 1")
            return JSONResponse({"status": "ok", "storage": store.backend, "workflow_storage": workflow_store.backend,
                                 "task_storage": task_store.backend,
                                 "persistent": store.backend == workflow_store.backend == task_store.backend == "postgres"})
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


@mcp.tool()
def task_create(idempotency_key: str, title: str, scope: dict[str, Any], identity: str,
                capabilities: list[str], input_contract: dict[str, Any], output_contract: dict[str, Any],
                input_data: dict[str, Any], dependencies: list[str] | None = None,
                parent_task_id: str | None = None, correlation_id: str | None = None,
                max_attempts: int = 3, timeout_seconds: int = 300,
                source: str = "user") -> dict[str, Any]:
    """Create a durable scoped task with idempotency, dependencies, contracts and lineage."""
    try:
        return {"status": "ok", "task": _task_store().create(
            idempotency_key=idempotency_key,title=title,scope=scope,identity=identity,
            capabilities=capabilities,input_contract=input_contract,output_contract=output_contract,
            input_data=input_data,dependencies=dependencies,parent_task_id=parent_task_id,
            correlation_id=correlation_id,max_attempts=max_attempts,timeout_seconds=timeout_seconds,source=source)}
    except TaskStoreError as exc:
        return {"status":"blocked","reason":str(exc)}


@mcp.tool()
def task_read(task_id: str) -> dict[str, Any]:
    """Read one task owned by the authenticated IRIS user."""
    item = _task_store().get(task_id)
    return {"status":"ok","task":item} if item else {"status":"not_found","task_id":task_id}


@mcp.tool()
def task_list(status: str | None = None, limit: int = 100) -> dict[str, Any]:
    """List durable tasks and their current states."""
    items = _task_store().list(status=status,limit=limit)
    return {"status":"ok","count":len(items),"tasks":items}


@mcp.tool()
def task_claim(worker_id: str, lease_seconds: int = 300) -> dict[str, Any]:
    """Claim the next dependency-ready task; independent tasks may be claimed concurrently by separate workers."""
    item = _task_store().claim_next(worker_id=worker_id,lease_seconds=lease_seconds)
    return {"status":"claimed","task":item} if item else {"status":"idle","task":None}


@mcp.tool()
def task_complete(task_id: str, output: dict[str, Any], evidence: list[Any], source: str) -> dict[str, Any]:
    """Complete a running task only when output and evidence are both present."""
    try: return {"status":"ok","task":_task_store().complete(task_id,output=output,evidence=evidence,source=source)}
    except TaskStoreError as exc: return {"status":"blocked","reason":str(exc)}


@mcp.tool()
def task_fail(task_id: str, error: str, retryable: bool, source: str) -> dict[str, Any]:
    """Record a failure and either schedule a bounded retry or mark the task failed."""
    try: return {"status":"ok","task":_task_store().fail(task_id,error=error,retryable=retryable,source=source)}
    except TaskStoreError as exc: return {"status":"blocked","reason":str(exc)}


@mcp.tool()
def task_cancel(task_id: str, source: str, explicit_user_command: bool) -> dict[str, Any]:
    """Cancel a task only with an explicit user command; cancellation is recorded in task history."""
    try: return {"status":"ok","task":_task_store().cancel(task_id,source=source,explicit_user_command=explicit_user_command)}
    except TaskStoreError as exc: return {"status":"blocked","reason":str(exc)}


@mcp.tool()
def task_recover_expired() -> dict[str, Any]:
    """Recover tasks whose worker leases expired after interruption or timeout."""
    return {"status":"ok",**_task_store().recover_expired()}


@mcp.tool()
def task_events(task_id: str) -> dict[str, Any]:
    """Read append-only lineage and state events for one task."""
    return {"status":"ok","events":_task_store().events(task_id)}
