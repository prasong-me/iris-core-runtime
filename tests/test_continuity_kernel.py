from fastapi.testclient import TestClient

from iris_core_runtime.api import create_app


def test_continuity_kernel_is_mounted_without_replacing_iris(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    headers = {"Authorization": "Bearer test-secret"}

    assert client.get("/health").status_code == 200
    iris_tools = client.get("/tools")
    assert iris_tools.status_code == 200
    iris_names = {item["name"] for item in iris_tools.json()["tools"]}
    assert "iris_ping" in iris_names
    assert "ck_run" not in iris_names

    ck_health = client.get("/continuity/health", headers=headers)
    assert ck_health.status_code == 200
    assert ck_health.json()["service"] == "continuity-kernel"
    assert ck_health.json()["host"] == "iris-core-runtime"


def test_continuity_mcp_catalog_is_separate_and_authenticated(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    assert client.get("/continuity/tools").status_code == 401
    response = client.get("/continuity/tools", headers={"Authorization": "Bearer test-secret"})
    assert response.status_code == 200
    names = {item["name"] for item in response.json()["tools"]}
    assert names == {"ck_status", "ck_run", "ck_checkpoints"}


def test_ck_run_blocks_mutation_without_explicit_authorization(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    response = client.post(
        "/continuity/mcp",
        headers={"Authorization": "Bearer test-secret"},
        json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "ck_run", "arguments": {
                "instruction": "Save a summary", "tool_name": "iris_summary_save",
                "arguments": {"scope_id": "default", "window_id": "ck-test", "summary_text": "not authorized"},
            }},
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["result"]["content"]
    import json
    result = json.loads(payload["result"]["content"][0]["text"])
    assert result["status"] == "BLOCKED_PERMISSION"
    assert result["action_result"]["status"] == "BLOCKED_PERMISSION"


def test_unknown_iris_tools_default_to_mutating():
    from continuity_kernel.host import IRISToolRegistry
    from iris_core_runtime.tools import ToolSpec
    from continuity_kernel.contracts import WorkItem, ContextSnapshot

    future_tool = ToolSpec(
        name="future_write_capability",
        description="A future capability with no explicit safety classification.",
        input_schema={"type": "object", "properties": {}},
        handler=lambda _ctx, _args: {"ok": True},
    )
    item = WorkItem(
        work_id="CK-test", instruction="test", target="iris-tool:future_write_capability",
        operation="call", requested_tool="future_write_capability",
    )
    discovered = IRISToolRegistry({"future_write_capability": future_tool}).discover(
        item, ContextSnapshot(source="test")
    )
    assert len(discovered) == 1
    assert discovered[0].mutating is True
    assert discovered[0].required_permission == "iris:write"


def test_ck_request_flag_cannot_override_disabled_server_mutation_policy(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    monkeypatch.delenv("CK_MUTATIONS_ENABLED", raising=False)
    client = TestClient(create_app(tmp_path))
    response = client.post(
        "/continuity/mcp",
        headers={"Authorization": "Bearer test-secret"},
        json={
            "jsonrpc": "2.0", "id": 11, "method": "tools/call",
            "params": {"name": "ck_run", "arguments": {
                "instruction": "Save a summary", "tool_name": "iris_summary_save",
                "authorized": True,
                "arguments": {"scope_id": "default", "window_id": "ck-disabled", "summary_text": "must not save"},
            }},
        },
    )
    assert response.status_code == 200
    import json
    result = json.loads(response.json()["result"]["content"][0]["text"])
    assert result["status"] == "BLOCKED_PERMISSION"
    assert "iris:write" in result["action_result"]["error"]


def test_ck_read_capability_runs_but_never_claims_independent_verification(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    response = client.post(
        "/continuity/mcp",
        headers={"Authorization": "Bearer test-secret"},
        json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "ck_run", "arguments": {
                "instruction": "Read the IRIS evidence state", "tool_name": "iris_state",
                "arguments": {"scope_id": "default", "limit": 5},
            }},
        },
    )
    assert response.status_code == 200
    import json
    result = json.loads(response.json()["result"]["content"][0]["text"])
    assert result["status"] == "EXECUTED_UNVERIFIED"
    assert result["verification"]["status"] == "NOT_CONFIGURED"
    assert result["checkpoint"]["status"] == "SAVED"


def test_ck_checkpoint_chain_detects_tampering(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path), raise_server_exceptions=False)
    headers = {"Authorization": "Bearer test-secret"}
    run = client.post(
        "/continuity/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "ck_run", "arguments": {
                "instruction": "Read status", "tool_name": "iris_ping", "arguments": {},
            }},
        },
    )
    assert run.status_code == 200
    checkpoint_path = tmp_path / "scopes" / "default" / "continuity-kernel" / "checkpoints.jsonl"
    content = checkpoint_path.read_text(encoding="utf-8")
    checkpoint_path.write_text(content.replace('"status":"EXECUTED_UNVERIFIED"', '"status":"COMPLETED_VERIFIED"'), encoding="utf-8")
    result = client.get("/continuity/health", headers=headers)
    assert result.status_code == 200
    assert result.json()["status"] == "degraded"
    assert result.json()["checkpoint_chain_valid"] is False


def test_ck_gateway_route_and_table_are_separate_from_iris_ledgers():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    gateway = (root / "supabase/functions/iris-runtime-gateway/index.ts").read_text()
    migration = (root / "supabase/migrations/20261227120000_ck_checkpoint_durability.sql").read_text()
    assert 'resource === "ck-checkpoints"' in gateway
    assert 'admin.rpc("ck_append_checkpoint"' in gateway
    assert 'admin.rpc("ck_verify_checkpoints"' in gateway
    assert "create table if not exists public.ck_checkpoints" in migration
    assert "public.iris_canonical_json(v_core)" in migration
    assert "public.ck_verify_checkpoints" in migration
    assert "from public.ck_checkpoints" in migration
    assert "public.iris_evidence_ledger" not in migration
    assert "public.iris_window_summaries" not in migration
