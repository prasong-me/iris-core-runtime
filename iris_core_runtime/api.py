from __future__ import annotations

import hmac
import json
import os
import re
import secrets
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .controller import RuntimeConfig, RuntimeController
from .errors import PathJailViolation, RuntimeGuardError
from .routes import RouteSpec
from .security import jailed_path
from .storage import PostgresEvidenceLedger, get_ledger, get_summary_store, storage_backend_name
from .tools import ToolContext, build_catalog, dispatch_config
from .oauth import OAuthStore, create_oauth_router, _require_consent
from .behavior import behavior_report, ingest_behavior_event
from .news import collect_news, read_news
from .openai_runtime import execute_openai_agent, configured_models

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
    model_config = ConfigDict(extra="forbid")
    scope_id: str = Field(default="default")
    evidence_id: str = Field(min_length=1)
    payload: dict[str, Any]


class OpenAIRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_id: str = Field(default="default", min_length=1, max_length=64)
    evidence_id: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
    input: str = Field(min_length=1, max_length=20000)
    model: str | None = Field(default=None, min_length=1, max_length=160)
    allow_dispatch: bool = False
    max_turns: int = Field(default=8, ge=1, le=12)
    max_dispatch_calls: int = Field(default=4, ge=0, le=8)


class CommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_id: str = Field(default="default")
    command: str = Field(min_length=1, max_length=4000)
    evidence_id: str | None = None


class BehaviorEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: dict[str, Any]


class NewsCollectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_items_per_feed: int = Field(default=15, ge=1, le=30)


class SummaryRequest(BaseModel):
    window_id: str = Field(min_length=1)
    summary_text: str = Field(min_length=1)
    artifact_refs: list[str] = Field(default_factory=list)


def create_app(workspace: Path | None = None, web_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="IRIS Core Runtime API")
    default_origins = "https://prasong-me.github.io,https://configuration-web.vercel.app,https://iris-recovery-desk-29.workspace-890365.chatgpt.site"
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
    default_workspace = "/tmp/iris-runtime" if os.getenv("VERCEL") else ".iris-runtime"
    runtime_workspace = workspace or Path(os.getenv("IRIS_RUNTIME_WORKSPACE", default_workspace))
    if _require_consent() and not os.getenv("IRIS_CONSENT_SECRET"):
        raise RuntimeGuardError("CONSENT_SECRET_REQUIRED_WHEN_ENFORCED")
    console_dir = web_dir or (Path(__file__).resolve().parents[1] / "web")
    oauth_store = OAuthStore()
    app.state.oauth_store = oauth_store
    app.include_router(create_oauth_router(oauth_store))
    tool_context = ToolContext(resolve_scope=lambda scope_id: _resolve_scope_workspace(runtime_workspace, scope_id))
    tool_catalog = build_catalog(tool_context)

    def require_bearer(authorization: str | None = Header(default=None)) -> None:
        if not oauth_store.verify_bearer(authorization):
            if not os.getenv("IRIS_API_TOKEN"):
                raise HTTPException(status_code=503, detail="API token is not configured")
            raise HTTPException(status_code=401, detail="Invalid or missing bearer token")

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Liveness only; does not imply database or Gateway connectivity."""
        return {"status": "ok"}

    @app.get("/ready", dependencies=[Depends(require_bearer)])
    def readiness() -> dict[str, Any]:
        """Authenticated readiness check that verifies the configured durable ledger."""
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, "default")
        try:
            ledger = get_ledger(scoped_workspace, "default")
            verification = ledger.verify()
            if verification.get("valid") is not True:
                raise RuntimeGuardError("LEDGER_CHAIN_INVALID")
            return {
                "status": "ready",
                "agent_models": list(configured_models()),
                "agent_key_configured": bool(os.getenv("OPENAI_API_KEY", "").strip()),
                "storage_backend": storage_backend_name(ledger),
                "consent_gated": bool(os.getenv("IRIS_CONSENT_SECRET")),
                "ledger": verification,
            }
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/tools")
    async def list_tools() -> dict[str, Any]:
        """Public catalog of what an MCP client can call. Schemas only, no secrets."""
        return {
            "service": "iris-core-runtime",
            "mcp_endpoint": "/mcp",
            "tools": [spec.public_definition() for spec in tool_catalog.values()],
        }

    @app.post("/command", dependencies=[Depends(require_bearer)])
    def command(request: CommandRequest) -> dict[str, Any]:
        text = request.command.strip()
        normalized = " ".join(text.lower().split())
        if normalized in {"help", "คำสั่ง", "ช่วยเหลือ", "วิธีใช้"}:
            return {
                "mode": "help",
                "commands": [
                    "ตรวจสถานะ — ตรวจว่า Runtime ตอบสนอง",
                    "อ่านหลักฐาน — อ่านและตรวจ hash-chain ของ scope",
                    "ดูเครื่องมือ — แสดง tool catalog จาก Runtime",
                    "คำสั่งอื่น — ส่งข้อความไปยัง route ที่ตั้งค่าไว้ฝั่ง Runtime",
                ],
            }
        if normalized in {"ตรวจสถานะ", "สถานะ", "status", "health", "ตรวจระบบ"}:
            return {"mode": "health", "status": "ok", "service": "iris-core-runtime"}
        if normalized in {"ดูเครื่องมือ", "รายการเครื่องมือ", "tools", "เครื่องมือ"}:
            return {"mode": "tools", "service": "iris-core-runtime", "tools": [spec.public_definition() for spec in tool_catalog.values()]}
        if normalized in {"อ่านหลักฐาน", "ตรวจหลักฐาน", "อ่านสถานะ", "state", "evidence"}:
            scoped_workspace = _resolve_scope_workspace(runtime_workspace, request.scope_id)
            ledger = get_ledger(scoped_workspace, request.scope_id)
            verification, entries = ledger.read_snapshot(20)
            return {
                "mode": "evidence",
                "scope_id": request.scope_id,
                "storage_backend": storage_backend_name(ledger),
                "ledger": verification,
                "entries": entries,
                "latest": entries[-1] if entries else None,
                "returned_count": len(entries),
                "complete": len(entries) == verification["entries"],
            }
        try:
            scoped_workspace = _resolve_scope_workspace(runtime_workspace, request.scope_id)
            config = dispatch_config()
            ledger = get_ledger(scoped_workspace, request.scope_id)
            controller = RuntimeController(scoped_workspace, config)
            controller.ledger = ledger
            evidence_id = request.evidence_id or ("console-" + secrets.token_urlsafe(18))
            result = controller.dispatch(evidence_id, {"command": text, "source": "iris-web-console"})
            return {"mode": "dispatch", "scope_id": request.scope_id, "command": text, **result}
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=503, detail=f"Dispatch unavailable: {exc}") from exc

    @app.post("/run", dependencies=[Depends(require_bearer)])
    def run(request: RunRequest) -> dict[str, Any]:
        """Compatibility endpoint. Execution routes are deployment-owned, never request-owned."""
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, request.scope_id)
        try:
            config = dispatch_config()
            ledger = get_ledger(scoped_workspace, request.scope_id)
            controller = RuntimeController(scoped_workspace, config)
            controller.ledger = ledger
            result = controller.dispatch(request.evidence_id, request.payload)
            return {
                "scope_id": request.scope_id,
                "storage_backend": storage_backend_name(ledger),
                **result,
            }
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=503, detail=f"Dispatch unavailable: {exc}") from exc

    @app.post("/ai/run", dependencies=[Depends(require_bearer)])
    async def run_openai(request: OpenAIRunRequest) -> dict[str, Any]:
        """Run the OpenAI Agents SDK through IRIS-owned tools and persist read-back evidence."""
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, request.scope_id)
        if request.model is not None and request.model not in configured_models():
            raise HTTPException(status_code=422, detail="MODEL_NOT_ALLOWED")
        try:
            return await execute_openai_agent(
                scope_id=request.scope_id,
                evidence_id=request.evidence_id,
                user_input=request.input,
                workspace=scoped_workspace,
                tool_context=tool_context,
                tool_catalog=tool_catalog,
                allow_dispatch=request.allow_dispatch,
                max_turns=request.max_turns,
                max_dispatch_calls=request.max_dispatch_calls,
                **({"requested_model": request.model} if request.model is not None else {}),
            )
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/state/{scope_id}", dependencies=[Depends(require_bearer)])
    def get_state(scope_id: str, limit: int = 20) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            ledger = get_ledger(scoped_workspace, scope_id)
            verification, entries = ledger.read_snapshot(limit)
            exists = verification["entries"] > 0
            backend = storage_backend_name(ledger)
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "scope_id": scope_id,
            "storage_backend": backend,
            "exists": exists,
            "ledger": verification,
            "entries": entries,
            "latest": entries[-1] if entries else None,
                "returned_count": len(entries),
                "complete": len(entries) == verification["entries"],
        }

    @app.post("/summary/{scope_id}", dependencies=[Depends(require_bearer)])
    def save_summary(scope_id: str, request: SummaryRequest) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            store = get_summary_store(scoped_workspace)
            saved = store.save_summary(scope_id, request.window_id, request.summary_text, request.artifact_refs)
            return {"status": "saved", **saved}
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/summary/{scope_id}", dependencies=[Depends(require_bearer)])
    def list_summaries(scope_id: str, limit: int = 20) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            store = get_summary_store(scoped_workspace)
            items = store.list_summaries(scope_id, limit)
            return {"scope_id": scope_id, "count": len(items), "summaries": items}
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/behavior/{scope_id}/events", dependencies=[Depends(require_bearer)])
    def record_behavior_event(scope_id: str, request: BehaviorEventRequest) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            return ingest_behavior_event(scoped_workspace, scope_id, request.event)
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/behavior/{scope_id}/report", dependencies=[Depends(require_bearer)])
    def get_behavior_report(scope_id: str, limit: int = 100) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            return behavior_report(scoped_workspace, scope_id, limit)
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/news/{scope_id}/collect", dependencies=[Depends(require_bearer)])
    def collect_news_route(scope_id: str, request: NewsCollectRequest) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            return collect_news(scoped_workspace, scope_id, request.max_items_per_feed)
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/news/{scope_id}", dependencies=[Depends(require_bearer)])
    def get_news_route(scope_id: str, limit: int = 50) -> dict[str, Any]:
        scoped_workspace = _resolve_scope_workspace(runtime_workspace, scope_id)
        try:
            return read_news(scoped_workspace, scope_id, limit)
        except RuntimeGuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/mcp")
    def mcp_get(request_obj: Request):
        from fastapi.responses import JSONResponse
        if not oauth_store.verify_bearer(request_obj.headers.get("authorization")):
            proto = request_obj.headers.get("x-forwarded-proto") or request_obj.url.scheme
            host = request_obj.headers.get("x-forwarded-host") or request_obj.headers.get("host") or request_obj.url.netloc
            base = f"{proto}://{host}".rstrip("/")
            raise HTTPException(status_code=401, detail="OAuth bearer token required", headers={"WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"'})
        return JSONResponse({"status": "ok", "transport": "streamable-http"}, status_code=200)

    @app.post("/mcp")
    def mcp_endpoint(request_obj: Request, request: dict[str, Any]):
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
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "serverInfo": {"name": "iris-core-runtime-mcp", "version": "1.0.3"}, "capabilities": {"tools": {"listChanged": False}, "resources": {"subscribe": False, "listChanged": False}}}}, headers={"Mcp-Session-Id": sid})
        if method == "resources/list":
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"resources": [{
                "uri": "ui://iris/control-center-v1.html",
                "name": "IRIS Control Center",
                "description": "IRIS ChatGPT App interface",
                "mimeType": "text/html;profile=mcp-app"
            }]}}, headers={"Mcp-Session-Id": sid})
        if method == "resources/read":
            uri = params.get("uri")
            if uri != "ui://iris/control-center-v1.html":
                return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Unknown resource"}}, headers={"Mcp-Session-Id": sid})
            widget_path = console_dir / "iris-chatgpt-app.html"
            if not widget_path.is_file():
                return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32603, "message": "IRIS App UI resource is missing"}}, headers={"Mcp-Session-Id": sid})
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"contents": [{
                "uri": uri, "mimeType": "text/html;profile=mcp-app",
                "text": widget_path.read_text(encoding="utf-8")
            }]}}, headers={"Mcp-Session-Id": sid})
        if method == "tools/list":
            tools = [spec.public_definition() for spec in tool_catalog.values()]
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}, headers={"Mcp-Session-Id": sid})
        if method == "tools/call":
            spec = tool_catalog.get(params.get("name") or "")
            if spec is None:
                return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"Unknown tool: {params.get('name')}"}}, headers={"Mcp-Session-Id": sid})
            try:
                result = spec.handler(tool_context, params.get("arguments") or {})
            except Exception as exc:
                return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32603, "message": f"{type(exc).__name__}: {exc}"}}, headers={"Mcp-Session-Id": sid})
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps(result)}]}}, headers={"Mcp-Session-Id": sid})
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method or tool: {method}"}}, headers={"Mcp-Session-Id": sid})

    if os.getenv("CONTINUITY_KERNEL_ENABLED", "true").strip().lower() not in {"0", "false", "off", "no"}:
        from continuity_kernel.api import create_continuity_app

        continuity_app = create_continuity_app(tool_context, tool_catalog, oauth_store, runtime_workspace)
        app.mount("/continuity", continuity_app, name="continuity-kernel")

    if console_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(console_dir), html=True), name="console")

    return app


app = create_app()
