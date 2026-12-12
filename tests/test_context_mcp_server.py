from __future__ import annotations

import os
from fastapi.testclient import TestClient
from iris_core_runtime import context_mcp_server


def test_mcp_http_requires_bearer_token(monkeypatch):
    monkeypatch.setenv("IRIS_CONTEXT_MCP_TOKEN", "x" * 40)
    client = TestClient(context_mcp_server.app)
    assert client.get("/mcp").status_code == 401
    response = client.get("/mcp", headers={"Authorization": "Bearer " + "x" * 40})
    assert response.status_code != 401


def test_health_reports_persistent_postgres_requirement_when_unconfigured(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("IRIS_CONTEXT_USER_ID", raising=False)
    client = TestClient(context_mcp_server.app)
    response = client.get("/healthz")
    assert response.status_code == 503
    assert response.json()["status"] == "error"
