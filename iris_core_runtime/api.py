from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

from .controller import RuntimeConfig, RuntimeController
from .errors import RuntimeBlocked
from .routes import RouteSpec


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    evidence_id: str = Field(min_length=1)
    payload: dict[str, Any]
    two_tier_mode: bool
    primary_route: str | None = None
    secondary_route: str | None = None
    max_attempts_on_route: int = Field(ge=1)
    routes: dict[str, dict[str, Any]]


def create_app(workspace: Path | None = None) -> FastAPI:
    app = FastAPI(title="IRIS Core Runtime API")
    allowed_origins = [
        origin.strip()
        for origin in os.getenv("IRIS_CORS_ORIGINS", "https://prasong-me.github.io").split(",")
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

    @app.get("/registry")
    async def registry_summary() -> dict[str, Any]:
        registry_path = Path(os.getenv("IRIS_MODULE_REGISTRY", "registry/modules.json"))
        try:
            registry = __import__("json").loads(registry_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            registry = {"expected_units": {"working_units": 5, "python_scripts": 61, "total": 66}, "modules": []}
        modules = registry.get("modules", [])
        expected = registry.get("expected_units", {"working_units": 5, "python_scripts": 61, "total": 66})
        return {
            "registry_id": registry.get("registry_id", "UNKNOWN"),
            "expected": expected,
            "registered": len(modules),
            "unregistered": max(0, int(expected.get("total", 66)) - len(modules)),
            "identity_complete": len(modules) == int(expected.get("total", 66)),
            "modules": modules,
        }

    @app.get("/modules/{module_id}")
    async def inspect_module(module_id: str) -> dict[str, Any]:
        if not module_id or len(module_id) > 64:
            raise HTTPException(status_code=400, detail="Invalid module ID")
        registry_path = Path(os.getenv("IRIS_MODULE_REGISTRY", "registry/modules.json"))
        try:
            registry = __import__("json").loads(registry_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Module registry not found")
        for module in registry.get("modules", []):
            if isinstance(module, dict) and module.get("module_id") == module_id:
                required = ("module_id", "name", "meaning", "capabilities", "function", "input_contract",
                            "output_contract", "dependencies", "interface", "state", "execution", "evidence")
                missing = [key for key in required if key not in module]
                return {"status": "OBSERVED" if not missing else "INCOMPLETE", "module": module, "missing_fields": missing}
        raise HTTPException(status_code=404, detail="Module ID not registered")

    @app.post("/run", dependencies=[Depends(require_bearer)])
    async def run(request: RunRequest) -> dict[str, Any]:
        primary = request.primary_route or os.getenv("IRIS_PRIMARY_ROUTE")
        secondary = request.secondary_route or os.getenv("IRIS_SECONDARY_ROUTE")
        if not primary or not secondary:
            raise HTTPException(status_code=422, detail="primary_route and secondary_route are required in request body or environment")
        try:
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
            controller = RuntimeController(runtime_workspace, config)
            return controller.dispatch(request.evidence_id, request.payload)
        except (KeyError, TypeError, ValueError, RuntimeBlocked) as exc:
            raise HTTPException(status_code=422, detail=f"Invalid runtime configuration: {exc}") from exc

    return app


app = create_app()
