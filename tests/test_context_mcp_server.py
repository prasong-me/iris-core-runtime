from fastapi.testclient import TestClient
from iris_core_runtime.context_mcp_server import BearerAuthMiddleware


async def downstream(scope, receive, send):
    await send({"type": "http.response.start", "status": 204, "headers": []})
    await send({"type": "http.response.body", "body": b""})


def test_mcp_http_requires_bearer_token(monkeypatch):
    monkeypatch.setenv("IRIS_CONTEXT_MCP_TOKEN", "x" * 40)
    client = TestClient(BearerAuthMiddleware(downstream))
    assert client.get("/mcp").status_code == 401
    response = client.get("/mcp", headers={"Authorization": "Bearer " + "x" * 40})
    assert response.status_code == 204


def test_mcp_auth_fails_closed_when_token_missing(monkeypatch):
    monkeypatch.delenv("IRIS_CONTEXT_MCP_TOKEN", raising=False)
    client = TestClient(BearerAuthMiddleware(downstream))
    assert client.get("/mcp").status_code == 503

# Exercise the bearer middleware independently of MCP session-manager lifespan.

def test_health_endpoint_reports_database_backing(monkeypatch):
    from contextlib import contextmanager

    class Connection:
        def execute(self, statement):
            assert statement == "SELECT 1"

    class FakeStore:
        backend = "postgres"
        @contextmanager
        def _connect(self):
            yield Connection()

    monkeypatch.setattr("iris_core_runtime.context_mcp_server._store", lambda: FakeStore())
    monkeypatch.setattr("iris_core_runtime.context_mcp_server._workflow_store", lambda: FakeStore())
    monkeypatch.setattr("iris_core_runtime.context_mcp_server._task_store", lambda: FakeStore())
    client = TestClient(BearerAuthMiddleware(__import__("iris_core_runtime.context_mcp_server", fromlist=["app"]).app.app))
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "storage": "postgres", "workflow_storage": "postgres", "task_storage": "postgres", "persistent": True}
