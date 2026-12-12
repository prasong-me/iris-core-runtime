from pathlib import Path

from fastapi.testclient import TestClient

from iris_core_runtime.api import create_app
from iris_core_runtime.routes import RouteResult, RouteRunner


class SuccessRunner(RouteRunner):
    def run(self, spec, payload, workspace):
        return RouteResult(spec.route_id, True, output={"accepted": payload})


def request_body():
    return {
        "evidence_id": "api-test-001",
        "payload": {"message": "hello"},
        "two_tier_mode": True,
        "primary_route": "primary",
        "secondary_route": "secondary",
        "max_attempts_on_route": 1,
        "routes": {
            "primary": {"kind": "python_callable", "config": {"callable": "builtins:print"}},
            "secondary": {"kind": "python_callable", "config": {"callable": "builtins:print"}},
        },
    }


def test_health():
    client = TestClient(create_app(Path("/tmp/iris-api-health")))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_run_success(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setattr("iris_core_runtime.controller.RUNNERS", {"python_callable": SuccessRunner()})
    client = TestClient(create_app(tmp_path))
    response = client.post("/run", headers={"Authorization": "Bearer test-secret"}, json=request_body())
    assert response.status_code == 200, response.text
    assert response.json()["success"] is True
    assert response.json()["selected_route"] == "primary"


def test_run_missing_routes_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.delenv("IRIS_PRIMARY_ROUTE", raising=False)
    monkeypatch.delenv("IRIS_SECONDARY_ROUTE", raising=False)
    body = request_body()
    body.pop("primary_route")
    body.pop("secondary_route")
    client = TestClient(create_app(tmp_path))
    response = client.post("/run", headers={"Authorization": "Bearer test-secret"}, json=body)
    assert response.status_code == 422


def test_run_requires_bearer_token(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = client.post("/run", json=request_body())
    assert response.status_code == 401


def test_github_pages_cors_preflight(tmp_path):
    client = TestClient(create_app(tmp_path))
    response = client.options(
        "/run",
        headers={
            "Origin": "https://prasong-me.github.io",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://prasong-me.github.io"
    assert "POST" in response.headers["access-control-allow-methods"]
