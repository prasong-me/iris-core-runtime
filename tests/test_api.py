from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from iris_core_runtime.api import create_app, _runtime_openai_tool_grants
from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.routes import RouteResult, RouteRunner


def test_openai_tool_grants_are_runtime_owned_and_validated(monkeypatch):
    catalog = {"iris_ping": object(), "workspace_write": object()}
    monkeypatch.delenv("IRIS_OPENAI_TOOL_GRANTS", raising=False)
    assert _runtime_openai_tool_grants(catalog) == ["iris_ping"]

    monkeypatch.setenv("IRIS_OPENAI_TOOL_GRANTS", '[ "workspace_write" ]')
    assert _runtime_openai_tool_grants(catalog) == ["workspace_write"]

    for invalid in (
        '["unknown_tool"]',
        '["iris_dispatch"]',
        '["workspace_write", "workspace_write"]',
        '{"not":"a list"}',
        'not-json',
    ):
        monkeypatch.setenv("IRIS_OPENAI_TOOL_GRANTS", invalid)
        with pytest.raises(RuntimeGuardError):
            _runtime_openai_tool_grants(catalog)


class SuccessRunner(RouteRunner):
    def run(self, spec, payload, workspace):
        return RouteResult(spec.route_id, True, output={"accepted": payload})


def request_body(scope_id: str = "default", evidence_id: str = "api-test-001"):
    return {
        "scope_id": scope_id,
        "evidence_id": evidence_id,
        "payload": {"message": "hello"},
    }


def test_health(tmp_path):
    client = TestClient(create_app(tmp_path))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_console_root_serves_html(tmp_path):
    client = TestClient(create_app(tmp_path))
    response = client.get("/")
    assert response.status_code == 200
    assert "IRIS Core Runtime" in response.text


def test_run_success_and_scope_state(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_ROUTES", '{"primary":{"kind":"python_callable","config":{"callable":"builtins:print"}},"secondary":{"kind":"python_callable","config":{"callable":"builtins:print"}}}')
    monkeypatch.setenv("IRIS_PRIMARY_ROUTE", "primary")
    monkeypatch.setenv("IRIS_SECONDARY_ROUTE", "secondary")
    monkeypatch.setattr("iris_core_runtime.controller.RUNNERS", {"python_callable": SuccessRunner()})
    client = TestClient(create_app(tmp_path))
    response = client.post(
        "/run",
        headers={"Authorization": "Bearer test-secret"},
        json=request_body(scope_id="repo-alpha", evidence_id="ev-001"),
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["success"] is True
    assert data["scope_id"] == "repo-alpha"
    assert data["selected_route"] == "primary"

    state = client.get("/state/repo-alpha", headers={"Authorization": "Bearer test-secret"})
    assert state.status_code == 200, state.text
    state_json = state.json()
    assert state_json["exists"] is True
    assert state_json["ledger"]["valid"] is True
    assert state_json["ledger"]["entries"] >= 1


def test_run_invalid_scope_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    for bad_scope in ("../escape", "..", "a/b", ".hidden"):
        response = client.post(
            "/run",
            headers={"Authorization": "Bearer test-secret"},
            json=request_body(scope_id=bad_scope),
        )
        assert response.status_code == 422


def test_state_requires_bearer_token(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = client.get("/state/default")
    assert response.status_code == 401


def test_run_fails_closed_without_server_routes(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.delenv("IRIS_ROUTES", raising=False)
    monkeypatch.delenv("IRIS_PRIMARY_ROUTE", raising=False)
    monkeypatch.delenv("IRIS_SECONDARY_ROUTE", raising=False)
    client = TestClient(create_app(tmp_path))
    response = client.post(
        "/run",
        headers={"Authorization": "Bearer test-secret"},
        json=request_body(),
    )
    assert response.status_code == 503
    assert "IRIS_ROUTES_NOT_CONFIGURED" in response.text


def test_run_rejects_client_supplied_route_definitions(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    body = request_body()
    body["routes"] = {"primary": {"kind": "command", "config": {"argv": ["/bin/sh"]}}}
    response = client.post("/run", headers={"Authorization": "Bearer test-secret"}, json=body)
    assert response.status_code == 422

def test_command_help_and_readonly_commands(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    headers = {"Authorization": "Bearer test-secret"}
    help_response = client.post("/command", headers=headers, json={"command": "ช่วยเหลือ"})
    assert help_response.status_code == 200
    assert help_response.json()["mode"] == "help"
    health = client.post("/command", headers=headers, json={"command": "ตรวจสถานะ"})
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    tools = client.post("/command", headers=headers, json={"command": "ดูเครื่องมือ"})
    assert tools.status_code == 200
    assert len(tools.json()["tools"]) == 14
    evidence = client.post("/command", headers=headers, json={"command": "อ่านหลักฐาน", "scope_id": "default"})
    assert evidence.status_code == 200
    assert evidence.json()["mode"] == "evidence"
    assert evidence.json()["ledger"]["valid"] is True


def test_command_dispatch_fails_closed_without_server_routes(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.delenv("IRIS_ROUTES", raising=False)
    client = TestClient(create_app(tmp_path))
    response = client.post(
        "/command",
        headers={"Authorization": "Bearer test-secret"},
        json={"command": "ตรวจ configuration-web"},
    )
    assert response.status_code == 503
    assert "IRIS_ROUTES_NOT_CONFIGURED" in response.text


def test_command_rejects_client_supplied_routes(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = client.post(
        "/command",
        headers={"Authorization": "Bearer test-secret"},
        json={"command": "run", "routes": {"primary": {"kind": "command"}}},
    )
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


def test_summary_roundtrip_and_auth(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    unauth = client.post("/summary/repo-alpha", json={"window_id": "w1", "summary_text": "hello"})
    assert unauth.status_code == 401
    saved = client.post(
        "/summary/repo-alpha",
        headers={"Authorization": "Bearer test-secret"},
        json={"window_id": "w1", "summary_text": "step 1 done", "artifact_refs": ["api.py"]},
    )
    assert saved.status_code == 200
    listed = client.get("/summary/repo-alpha", headers={"Authorization": "Bearer test-secret"})
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
    assert listed.json()["summaries"][0]["window_id"] == "w1"


def test_configuration_web_cors_preflight(tmp_path):
    client = TestClient(create_app(tmp_path))
    response = client.options(
        "/run",
        headers={
            "Origin": "https://configuration-web.vercel.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://configuration-web.vercel.app"


def test_run_rejects_unbounded_attempt_budget(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    body = request_body()
    body["max_attempts_on_route"] = 100000
    response = client.post("/run", headers={"Authorization": "Bearer test-secret"}, json=body)
    assert response.status_code == 422


def test_state_entries_come_from_ledger_interface(tmp_path):
    from iris_core_runtime.evidence import EvidenceLedger

    ledger = EvidenceLedger(tmp_path)
    for index in range(3):
        ledger.append("EVENT", {"evidence_id": f"ev-{index}"})
    recent = ledger.read_recent(2)
    assert [entry["payload"]["evidence_id"] for entry in recent] == ["ev-1", "ev-2"]
    assert ledger.read_recent(0)[-1]["payload"]["evidence_id"] == "ev-2"
    assert len(ledger.read_recent(1000)) == 3


def test_command_accepts_oauth_access_token(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    app = create_app(tmp_path)
    oauth = app.state.oauth_store
    issued = oauth.issue_token("mobile-client", "iris:mcp")
    client = TestClient(app)
    response = client.post(
        "/command",
        headers={"Authorization": "Bearer " + issued["access_token"]},
        json={"command": "ช่วยเหลือ"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "help"



def test_ready_requires_auth_and_verifies_file_ledger(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    assert client.get("/ready").status_code == 401
    response = client.get("/ready", headers={"Authorization": "Bearer test-secret"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ready"
    assert response.json()["storage_backend"] == "file"
    assert response.json()["ledger"]["valid"] is True


def test_ready_fails_closed_without_supabase_gateway_token(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "supabase_http")
    monkeypatch.setenv("IRIS_SUPABASE_GATEWAY_URL", "https://example.supabase.co/functions/v1/iris-runtime-gateway")
    monkeypatch.delenv("IRIS_SUPABASE_GATEWAY_TOKEN", raising=False)
    client = TestClient(create_app(tmp_path))
    response = client.get("/ready", headers={"Authorization": "Bearer test-secret"})
    assert response.status_code == 503
    assert "SUPABASE_HTTP_GATEWAY_CONFIG_REQUIRED" in response.text


def test_openai_endpoint_fails_closed_without_api_key(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("IRIS_OPENAI_MODEL", raising=False)
    client = TestClient(create_app(tmp_path))
    response = client.post(
        "/ai/run",
        headers={"Authorization": "Bearer test-secret"},
        json={"scope_id": "default", "evidence_id": "openai-test-001", "input": "Inspect current state."},
    )
    assert response.status_code == 503
    assert "OPENAI_API_KEY_REQUIRED" in response.text


def test_read_state_reports_supabase_http_backend(monkeypatch, tmp_path):
    from iris_core_runtime.tools import ToolContext, read_state

    class FakeLedger:
        backend = "supabase_http"

        def read_snapshot(self, limit):
            return {"valid": True, "entries": 1}, [{"payload": {"evidence_id": "fake-1"}}]

    monkeypatch.setattr("iris_core_runtime.tools.get_ledger", lambda *args: FakeLedger())
    result = read_state(ToolContext(resolve_scope=lambda _scope: tmp_path), {})
    assert result["storage_backend"] == "supabase_http"
    assert result["ledger"]["valid"] is True


def test_ready_reports_consent_gated(tmp_path, monkeypatch):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    monkeypatch.setenv("IRIS_CONSENT_SECRET", "operator-pass")
    client = TestClient(create_app(tmp_path))
    response = client.get("/ready", headers={"Authorization": "Bearer test-secret"})
    assert response.status_code == 200, response.text
    assert response.json()["consent_gated"] is True
