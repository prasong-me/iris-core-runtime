import json

from fastapi.testclient import TestClient

from continuity_kernel.api import create_continuity_app
from iris_core_runtime.oauth import OAuthStore
from iris_core_runtime.tools import ToolContext, build_catalog


def _call(client, token, name, arguments):
    response = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {token}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}},
    )
    assert response.status_code == 200
    return json.loads(response.json()["result"]["content"][0]["text"])


def test_continuity_checkpoints_are_isolated_per_scope(tmp_path, monkeypatch):
    token = "local-test-token"
    monkeypatch.setenv("IRIS_API_TOKEN", token)
    context = ToolContext(resolve_scope=lambda scope: tmp_path / "scopes" / scope)
    catalog = build_catalog(context)
    app = create_continuity_app(context, catalog, OAuthStore(), tmp_path)
    client = TestClient(app)

    for scope in ("alpha", "beta"):
        result = _call(client, token, "ck_run", {
            "instruction": f"Read-only ping for {scope}", "tool_name": "iris_ping",
            "arguments": {}, "scope_id": scope, "authorized": False,
        })
        assert result["status"] == "EXECUTED_UNVERIFIED"
        checkpoints = _call(client, token, "ck_checkpoints", {"scope_id": scope, "limit": 10})
        assert checkpoints["count"] == 1
        assert checkpoints["valid"] is True

    alpha_path = tmp_path / "scopes" / "alpha" / "continuity-kernel" / "checkpoints.jsonl"
    beta_path = tmp_path / "scopes" / "beta" / "continuity-kernel" / "checkpoints.jsonl"
    assert alpha_path.exists() and beta_path.exists()
    assert alpha_path.read_text() != beta_path.read_text()
