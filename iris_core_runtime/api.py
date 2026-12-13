from __future__ import annotations

import hmac
import json
import os
import re
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .controller import RuntimeConfig, RuntimeController
from .errors import PathJailViolation, RuntimeBlocked
from .routes import RouteSpec
from .security import jailed_path
from .storage import PostgresEvidenceLedger, get_ledger, get_summary_store
from .oauth import OAuthStore, create_oauth_router

SCOPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _resolve_scope_workspace(base_workspace: Path, scope_id: str) -> Path:
    if not SCOPE_RE.fullmatch(scope_id) or ".." in scope_id:
        raise HTTPException(status_code=422, detail=f"Invalid scope_id: {scope_id!r}")
    try:
        scopes_root = jailed_path(base_workspace, "scopes")
        return jailed_path(scopes_root, scope_id)
    except PathJailViolation as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    scope_id: str = Field(default="default")
    evidence_id: str = Field(min_length=1)
    payload: dict[str, Any]
    two_tier_mode: bool
    primary_route: str | None = None
    secondary_route: str | None = None
    max_attempts_on_route: int = Field(ge=1)
    routes: dict[str, dict[str, Any]]


class SummaryRequest(BaseModel):
    window_id: str = Field(min_length=1)
    summary_text: str = Field(min_length=1)
    artifact_refs: list[str] = Field(default_factory=list)


def create_app(workspace: Path | None = None, web_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="IRIS Core Runtime API")
    default_origins = "https://prasong-me.github.io,https://configuration-web.vercel.app"
    allowed_origins = [
        origin.strip()
        for origin in os.getenv("IRIS_CORS_ORIGINS", default_origins).split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    runtime_workspace = workspace or Path(os.getenv("IRIS_RUNTIME_WORKSPACE", ".iris-runtime"))
    console_dir = web_dir or (Path(__file__).resolve().parents[1] / "web")
    oauth_store = OAuthStore()
    app.include_router(create_oauth_router(oauth_store))

    async def require_bearer(authorization: str | None = Header(default=None)) -> None:
        expected = os.getenv("IRIS_API_TOKEN")
        if not expected:
            raise HTTPException(status_code=503, detail="API token is not configured")
        scheme, _, supplied = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not supplied or not hmac.compare_digest(supplied, expected):
            raise HTTPException(status_code=401, detail="Invalid or missing bearer token")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/run", dependencies=[Depends(require_bearer)])
    async def run(request: RunRequest) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, request.scope_id)
        primary = request.primary_route or os.getenv("IRIS_PRIMARY_ROUTE")
        secondary = request.secondary_route or os.getenv("IRIS_SECONDARY_ROUTE")
        if not primary or not secondary:
            raise HTTPException(
                status_code=422,
                detail="primary_route and secondary_route are required in request body or environment",
            )
        try:
            ledger = get_ledger(scoped_workspace, request.scope_id)
            route_specs = {
                route_id: RouteSpec(route_id=route_id, kind=spec["kind"], config=spec.get("config", {}))
                for route_id, spec in request.routes.items()
            }
            config = RuntimeConfig(
                two_tier_mode=request.two_tier_mode,
                primary_route=primary,
                secondary_route=secondary,
                max_attempts_on_route=request.max_attempts_on_route,
                routes=route_specs,
            )
            controller = RuntimeController(scoped_workspace, config)
            controller.ledger = ledger
            result = controller.dispatch(request.evidence_id, request.payload)
            return {
                "scope_id": request.scope_id,
                "storage_backend": "postgres" if isinstance(ledger, PostgresEvidenceLedger) else "file",
                **result,
            }
        except (KeyError, TypeError, ValueError, RuntimeBlocked) as exc:
            raise HTTPException(status_code=422, detail=f"Invalid runtime configuration: {exc}") from exc

    @app.get("/state/{scope_id}", dependencies=[Depends(require_bearer)])
    async def get_state(scope_id: str, limit: int = 20) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            ledger = get_ledger(scoped_workspace, scope_id)
            verification = ledger.verify()
            if isinstance(ledger, PostgresEvidenceLedger):
                entries = ledger.read_recent(limit)
                exists = verification["entries"] > 0
                backend = "postgres"
            else:
                exists = ledger.path.exists()
                entries = []
                if exists:
                    lines = [ln for ln in ledger.path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                    capped = max(1, min(limit, 100))
                    entries = [json.loads(ln) for ln in lines[-capped:]]
                backend = "file"
        except RuntimeBlocked as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "scope_id": scope_id,
            "storage_backend": backend,
            "exists": exists,
            "ledger": verification,
            "entries": entries,
            "latest": entries[-1] if entries else None,
        }

    @app.post("/summary/{scope_id}", dependencies=[Depends(require_bearer)])
    async def save_summary(scope_id: str, request: SummaryRequest) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            store = get_summary_store(scoped_workspace)
            saved = store.save_summary(scope_id, request.window_id, request.summary_text, request.artifact_refs)
            return {"status": "saved", **saved}
        except RuntimeBlocked as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/summary/{scope_id}", dependencies=[Depends(require_bearer)])
    async def list_summaries(scope_id: str, limit: int = 20) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            store = get_summary_store(scoped_workspace)
            items = store.list_summaries(scope_id, limit)
            return {"scope_id": scope_id, "count": len(items), "summaries": items}
        except RuntimeBlocked as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/mcp")
    async def mcp_get(request_obj: Request):
        from fastapi.responses import JSONResponse
        if not oauth_store.verify_bearer(request_obj.headers.get("authorization")):
            proto = request_obj.headers.get("x-forwarded-proto") or request_obj.url.scheme
            host = request_obj.headers.get("x-forwarded-host") or request_obj.headers.get("host") or request_obj.url.netloc
            base = f"{proto}://{host}".rstrip("/")
            raise HTTPException(status_code=401, detail="OAuth bearer token required", headers={"WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"'})
        return JSONResponse({"status": "ok", "transport": "streamable-http"}, status_code=200)

    @app.post("/mcp")
    async def mcp_endpoint(request_obj: Request, request: dict[str, Any]):
        from fastapi.responses import JSONResponse, Response
        if not oauth_store.verify_bearer(request_obj.headers.get("authorization")):
            proto = request_obj.headers.get("x-forwarded-proto") or request_obj.url.scheme
            host = request_obj.headers.get("x-forwarded-host") or request_obj.headers.get("host") or request_obj.url.netloc
            base = f"{proto}://{host}".rstrip("/")
            raise HTTPException(status_code=401, detail="OAuth bearer token required", headers={"WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"'})
        req_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params") or {}
        sid = request_obj.headers.get("mcp-session-id") or "iris-session-1"
        if method.startswith("notifications/"):
            return Response(status_code=202, headers={"Mcp-Session-Id": sid})
        if method == "ping":
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}}, headers={"Mcp-Session-Id": sid})
        if method == "initialize":
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "serverInfo": {"name": "iris-core-runtime-mcp", "version": "1.0.3"}, "capabilities": {"tools": {"listChanged": False}}}}, headers={"Mcp-Session-Id": sid})
        if method == "tools/list":
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"tools": [{"name": "iris_ping", "description": "Verify live IRIS Core Runtime MCP connection.", "inputSchema": {"type": "object", "properties": {}}}]}}, headers={"Mcp-Session-Id": sid})
        if method == "tools/call" and params.get("name") == "iris_ping":
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps({"status": "ok", "service": "iris-core-runtime"})}]}}, headers={"Mcp-Session-Id": sid})
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method or tool: {method}"}}, headers={"Mcp-Session-Id": sid})

    if console_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(console_dir), html=True), name="console")

    return app


app = create_app()
