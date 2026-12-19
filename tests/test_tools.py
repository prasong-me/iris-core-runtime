import json
from pathlib import Path

from fastapi.testclient import TestClient

from iris_core_runtime.api import create_app
from iris_core_runtime.routes import RouteResult, RouteRunner
from iris_core_runtime.tools import ToolContext, build_catalog, catalog_definitions

EXPECTED_TOOLS = {"iris_ping", "iris_state", "iris_dispatch", "iris_summaries", "iris_summary_save", "iris_behavior_record", "iris_behavior_report", "iris_news_collect", "iris_news_read", "resume_load", "resume_locate", "resume_reconstruct", "resume_continue", "resume_save"}


def _catalog_definitions() -> list[dict]:
    return catalog_definitions(ToolContext(resolve_scope=lambda _: Path(".")))


def _rpc(client, token, method, params=None):
    return client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )


class RecordingRunner(RouteRunner):
    def __init__(self):
        self.calls = []

    def run(self, spec, payload, workspace):
        self.calls.append(spec.route_id)
        return RouteResult(spec.route_id, True, output={"echo": payload})


def test_tool_catalog_is_public_and_complete(tmp_path):
    client = TestClient(create_app(tmp_path))
    response = client.get("/tools")
    assert response.status_code == 200
    body = response.json()
    assert {tool["name"] for tool in body["tools"]} == EXPECTED_TOOLS
    assert body["mcp_endpoint"] == "/mcp"
    for tool in body["tools"]:
        assert tool["description"] and tool["inputSchema"]["type"] == "object"


def test_mcp_tools_list_matches_catalog(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = _rpc(client, "test-secret", "tools/list")
    assert response.status_code == 200
    names = {tool["name"] for tool in response.json()["result"]["tools"]}
    assert names == EXPECTED_TOOLS


def test_mcp_ping_returns_ok(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = _rpc(client, "test-secret", "tools/call", {"name": "iris_ping", "arguments": {}})
    payload = json.loads(response.json()["result"]["content"][0]["text"])
    assert payload == {"status": "ok", "service": "iris-core-runtime"}


def test_mcp_unknown_tool_is_a_jsonrpc_error(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = _rpc(client, "test-secret", "tools/call", {"name": "rm_rf", "arguments": {}})
    body = response.json()
    assert body["error"]["code"] == -32602
    assert "result" not in body


def test_mcp_requires_a_bearer_token(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401


def test_dispatch_tool_fails_closed_without_server_routes(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.delenv("IRIS_ROUTES", raising=False)
    client = TestClient(create_app(tmp_path))
    response = _rpc(
        client,
        "test-secret",
        "tools/call",
        {"name": "iris_dispatch", "arguments": {"evidence_id": "mcp-1", "payload": {"task": "x"}}},
    )
    message = response.json()["error"]["message"]
    assert "IRIS_ROUTES_NOT_CONFIGURED" in message


def test_dispatch_tool_runs_server_configured_routes(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv(
        "IRIS_ROUTES",
        json.dumps(
            {
                "primary": {"kind": "python_callable", "config": {"callable": "builtins:print"}},
                "secondary": {"kind": "python_callable", "config": {"callable": "builtins:print"}},
            }
        ),
    )
    monkeypatch.setenv("IRIS_PRIMARY_ROUTE", "primary")
    monkeypatch.setenv("IRIS_SECONDARY_ROUTE", "secondary")
    runner = RecordingRunner()
    monkeypatch.setattr("iris_core_runtime.controller.RUNNERS", {"python_callable": runner})
    client = TestClient(create_app(tmp_path))

    response = _rpc(
        client,
        "test-secret",
        "tools/call",
        {"name": "iris_dispatch", "arguments": {"evidence_id": "mcp-2", "scope_id": "ai-scope", "payload": {"task": "run"}}},
    )
    result = json.loads(response.json()["result"]["content"][0]["text"])
    assert result["success"] is True
    assert result["selected_route"] == "primary"
    assert result["scope_id"] == "ai-scope"
    assert runner.calls == ["primary"]

    state = _rpc(client, "test-secret", "tools/call", {"name": "iris_state", "arguments": {"scope_id": "ai-scope"}})
    state_payload = json.loads(state.json()["result"]["content"][0]["text"])
    assert state_payload["ledger"]["valid"] is True
    assert state_payload["ledger"]["entries"] == 2


def test_dispatch_tool_cannot_choose_its_own_route(monkeypatch, tmp_path):
    """A caller supplying route definitions must not be able to change what runs."""
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv(
        "IRIS_ROUTES",
        json.dumps(
            {
                "primary": {"kind": "python_callable", "config": {"callable": "builtins:print"}},
                "secondary": {"kind": "python_callable", "config": {"callable": "builtins:print"}},
            }
        ),
    )
    monkeypatch.setenv("IRIS_PRIMARY_ROUTE", "primary")
    monkeypatch.setenv("IRIS_SECONDARY_ROUTE", "secondary")
    runner = RecordingRunner()
    monkeypatch.setattr("iris_core_runtime.controller.RUNNERS", {"python_callable": runner})
    client = TestClient(create_app(tmp_path))

    response = _rpc(
        client,
        "test-secret",
        "tools/call",
        {
            "name": "iris_dispatch",
            "arguments": {
                "evidence_id": "mcp-3",
                "payload": {"task": "run"},
                "routes": {"primary": {"kind": "command", "config": {"argv": ["/bin/sh"]}}},
            },
        },
    )
    result = json.loads(response.json()["result"]["content"][0]["text"])
    assert result["selected_route"] == "primary"
    assert runner.calls == ["primary"]


def test_summary_tools_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    saved = _rpc(
        client,
        "test-secret",
        "tools/call",
        {"name": "iris_summary_save", "arguments": {"scope_id": "ai", "window_id": "w1", "summary_text": "done"}},
    )
    assert json.loads(saved.json()["result"]["content"][0]["text"])["status"] == "saved"
    listed = _rpc(client, "test-secret", "tools/call", {"name": "iris_summaries", "arguments": {"scope_id": "ai"}})
    payload = json.loads(listed.json()["result"]["content"][0]["text"])
    assert payload["count"] == 1


def test_published_web_catalog_matches_registry():
    """The console ships the same catalog the server serves, or CI fails."""
    web_catalog = json.loads((Path(__file__).resolve().parents[1] / "web" / "tools.json").read_text(encoding="utf-8"))
    assert web_catalog["tools"] == _catalog_definitions()
    assert set(build_catalog(ToolContext(resolve_scope=lambda _: Path(".")))) == EXPECTED_TOOLS
