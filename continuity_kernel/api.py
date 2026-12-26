"""Namespaced HTTP and MCP surface for Continuity Kernel."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from .host import build_kernel
from .state import CheckpointLedger


def create_continuity_app(tool_context, iris_catalog, oauth_store, workspace: Path) -> FastAPI:
    ck = FastAPI(title="Continuity Kernel")
    def kernel_for_scope(scope_id: str = "default"):
        scoped_workspace = tool_context.resolve_scope(scope_id)
        return build_kernel(tool_context, iris_catalog, scoped_workspace)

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
                "description": "Run one registered IRIS capability through the seven-layer Continu¶»§q«^