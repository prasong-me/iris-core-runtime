from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pathlib import Path
from uuid import uuid4
import os
from iris.config import SKILLS_DIR, TOOLS_DIR, WORKSPACES_DIR, DATA_DIR
from iris.models import TaskRequest
from iris.registry import Registry
from iris.runtime.executor import Runtime
from iris.runtime.workspace import WorkspaceManager
from iris.backend.evidence import EvidenceStore
from iris.tools.handlers import echo
from iris.tools.command import execute_command
from iris.tools.adapters import CallableToolAdapter
from iris.tools.python_runtime import execute_python_tool
from iris.providers.openai_responses import OpenAIResponsesToolAdapter
from iris.core.controller import CoreController, PermissionDenied
from iris.auth import (AuthNotConfigured, COOKIE_NAME, SESSION_TTL_SECONDS, configured,
                       issue_session, verify_password, verify_session)
from iris.awpic import AWPICStore
from iris.awpic_models import AWPICCreateRequest, ChecklistUpdateRequest, AWPICAssignRequest

app = FastAPI(title="IRIS Unified API", version="0.2.5",
              description="Modular orchestration starter for IRIS")

@app.middleware("http")
async def require_authenticated_session(request: Request, call_next):
    # Health and login remain available for bootstrapping/monitoring. All operational
    # APIs fail closed until credentials and a signing secret are configured.
    if request.url.path.startswith("/v1/"):
        if not configured():
            return Response(
                content='{"detail":"Authentication is not configured. Set IRIS_AUTH_PASSWORD and IRIS_AUTH_SECRET."}',
                status_code=503, media_type="application/json",
            )
        session_data = verify_session(request.cookies.get(COOKIE_NAME))
        if not session_data:
            return Response(content='{"detail":"Authentication required"}',
                            status_code=401, media_type="application/json")
        request.state.session = session_data
    return await call_next(request)

@app.post("/auth/login")
def login(request: Request, response: Response, payload: dict):
    if not configured():
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    password = payload.get("password")
    if not isinstance(password, str) or not verify_password(password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    response.set_cookie(
        key=COOKIE_NAME, value=issue_session(), httponly=True, secure=os.getenv("IRIS_COOKIE_SECURE", "1") == "1",
        samesite="strict", max_age=SESSION_TTL_SECONDS, path="/",
    )
    return {"authenticated": True, "expires_in": SESSION_TTL_SECONDS}

@app.get("/auth/session")
def session(request: Request):
    if not configured():
        return {"authenticated": False, "configured": False}
    data = verify_session(request.cookies.get(COOKIE_NAME))
    return {"authenticated": data is not None, "configured": True,
            "expires_at": data.get("exp") if data else None}

@app.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="strict")
    return {"authenticated": False}

registry = Registry(SKILLS_DIR, TOOLS_DIR)
runtime = Runtime()
runtime.register_adapter("echo", CallableToolAdapter(echo, "local_python"), source="builtin")
runtime.register_adapter("command_exec", CallableToolAdapter(execute_command, "host_command"), source="builtin")
runtime.register_adapter("python_exec", CallableToolAdapter(execute_python_tool, "isolated_python_process"), source="builtin")
runtime.register_adapter("ai_provider_dispatch", OpenAIResponsesToolAdapter(), source="builtin_provider_adapter")
evidence = EvidenceStore(DATA_DIR)
controller = CoreController(registry, runtime, WorkspaceManager(WORKSPACES_DIR), evidence)
awpic = AWPICStore(DATA_DIR)

@app.get("/", include_in_schema=False)
def web_app():
    """Serve the single-file IRIS Web App without changing the task API."""
    return FileResponse(Path(__file__).resolve().parent.parent / "web" / "index.html")

@app.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest():
    return FileResponse(
        Path(__file__).resolve().parent.parent / "web" / "manifest.webmanifest",
        media_type="application/manifest+json",
    )

@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(
        Path(__file__).resolve().parent.parent / "web" / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )

@app.get("/icon.svg", include_in_schema=False)
def web_icon():
    return FileResponse(
        Path(__file__).resolve().parent.parent / "web" / "icon.svg",
        media_type="image/svg+xml",
    )

@app.get("/icon-192.png", include_in_schema=False)
def web_icon_192():
    return FileResponse(
        Path(__file__).resolve().parent.parent / "web" / "icon-192.png",
        media_type="image/png",
    )

@app.get("/icon-512.png", include_in_schema=False)
def web_icon_512():
    return FileResponse(
        Path(__file__).resolve().parent.parent / "web" / "icon-512.png",
        media_type="image/png",
    )

@app.get("/health")
def health():
    return {"status": "ok", "service": "iris", "version": "0.2.5", "auth_configured": configured()}

@app.get("/v1/capabilities")
def capabilities():
    return controller.discover()

@app.post("/v1/tasks")
def create_task(request: Request, task_request: TaskRequest):
    try:
        return controller.run_task(
            task_request.skill_id, task_request.input,
            list(request.state.session.get("permissions", [])),
        )
    except PermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Execution failed: {exc}")

@app.get("/v1/evidence")
def list_evidence():
    return {"items": evidence.list()}


@app.get("/v1/awpic/packages")
def list_awpic_packages():
    return {"items": awpic.list()}

@app.post("/v1/awpic/packages")
def create_awpic_package(payload: AWPICCreateRequest):
    package = awpic.create(payload.model_dump())
    evidence.record({"record_type": "lifecycle_event", "event_id": f"evt_{uuid4().hex}",
                     "work_package_id": package["work_package_id"], "event_type": "AWPIC_GENERATED",
                     "details": {"snapshot_id": package["snapshot_id"], "recipient": package["recipient"], "dispatch_status": "NOT_AVAILABLE"}})
    evidence.record({"record_type": "awpic_work_package", "work_package_id": package["work_package_id"],
                     "parent_task_id": package.get("parent_task_id"), "status": package["status"],
                     "revision": package["revision"]})
    return package

@app.get("/v1/awpic/packages/{package_id}")
def get_awpic_package(package_id: str):
    package = awpic.get(package_id)
    if not package:
        raise HTTPException(status_code=404, detail="Unknown work package")
    return package

@app.patch("/v1/awpic/packages/{package_id}/checklist/{item_id}")
def update_awpic_checklist(package_id: str, item_id: str, payload: ChecklistUpdateRequest):
    package = awpic.update_checklist(package_id, item_id, payload.completed)
    if not package:
        raise HTTPException(status_code=404, detail="Unknown work package or checklist item")
    evidence.record({"record_type": "lifecycle_event", "event_id": f"evt_{uuid4().hex}",
                     "work_package_id": package_id, "event_type": "AWPIC_CHECKLIST_UPDATED",
                     "details": {"snapshot_id": package["snapshot_id"], "parent_snapshot_id": package["parent_snapshot_id"],
                                 "checklist_item_id": item_id, "completed": payload.completed, "revision": package["revision"]}})
    return package

@app.post("/v1/awpic/packages/{package_id}/assign")
def assign_awpic_package(package_id: str, payload: AWPICAssignRequest):
    package = awpic.assign(package_id, payload.recipient)
    if not package:
        raise HTTPException(status_code=404, detail="Unknown work package")
    evidence.record({"record_type": "lifecycle_event", "event_id": f"evt_{uuid4().hex}",
                     "work_package_id": package_id, "event_type": "AWPIC_ASSIGNED_NOT_SENT",
                     "details": {"snapshot_id": package["snapshot_id"], "parent_snapshot_id": package["parent_snapshot_id"],
                                 "recipient": payload.recipient, "dispatch_status": "NOT_SENT"}})
    return package
