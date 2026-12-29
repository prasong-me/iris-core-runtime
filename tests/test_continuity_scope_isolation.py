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


def test_handoff_exact_receipt_and_scope_survive_new_instance(tmp_path, monkeypatch):
    token = "test-token"
    monkeypatch.setenv("IRIS_API_TOKEN", token)
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    monkeypatch.setenv("CK_STORAGE_BACKEND", "local_jsonl")
    context = ToolContext(resolve_scope=lambda scope: tmp_path / "scopes" / scope)
    catalog = build_catalog(context)
    first = TestClient(create_continuity_app(context, catalog, OAuthStore(), tmp_path))
    result = _call(first, token, "ck_run", {"instruction": "Read alpha", "scope_id": "alpha",
                    "tool_name": "iris_state", "arguments": {}})
    handoff = result["handoff"]
    assert result["action_result"]["data"]["scope_id"] == "alpha"
    assert handoff["readback_status"] == "OWNER_RECORD_MATCHED"
    receipt = handoff["receipt"]
    assert receipt["work_id"] == result["work_item"]["work_id"]
    assert receipt["entry_hash"] == result["checkpoint"]["entry_hash"]
    assert receipt["scope_id"] == "alpha"
    from continuity_kernel.state import get_checkpoint_ledger
    ledger = get_checkpoint_ledger(context.resolve_scope("alpha") / "continuity-kernel", "alpha")
    for i in range(101):
        ledger.save_checkpoint({"work_id": f"later-{i}", "scope_id": "alpha"})
    second = TestClient(create_continuity_app(context, catalog, OAuthStore(), tmp_path))
    latest = _call(second, token, "ck_checkpoints", {"scope_id": "alpha", "limit": 100})
    assert latest["count"] == 102 and latest["returned_count"] == 100 and not latest["complete"]
    observed = _call(second, token, "ck_checkpoints", {"scope_id": "alpha", "receipt": receipt})
    assert observed["receipt"] == receipt
    assert observed["record"]["checkpoint"]["action_result"] == result["action_result"]
    assert observed["count"] == 102
    recovered = _call(second, token, "ck_checkpoints", {
        "scope_id": "alpha", "work_id": receipt["work_id"]})
    assert recovered["lookup_status"] == "OWNER_RECORD_MATCHED"
    assert {k: v for k, v in recovered.items() if k != "lookup_status"} == observed
    absent = _call(second, token, "ck_checkpoints", {
        "scope_id": "alpha", "work_id": "not-recorded"})
    assert absent["lookup_status"] == "OWNER_RECORD_NOT_FOUND"
    assert absent["count"] == 102 and "record" not in absent
    other = _call(second, token, "ck_checkpoints", {
        "scope_id": "beta", "work_id": receipt["work_id"]})
    assert other["lookup_status"] == "OWNER_RECORD_NOT_FOUND"
    assert other["count"] == 0 and "record" not in other
    conflict = second.post("/mcp", headers={"Authorization": f"Bearer {token}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": "ck_checkpoints", "arguments": {
                  "scope_id": "alpha", "receipt": receipt, "work_id": receipt["work_id"]}}})
    assert "CK_CHECKPOINT_SELECTOR_CONFLICT" in conflict.json()["error"]["message"]
    # Mismatch is an error, not absence or a new action.
    for scope, wrong in [("beta", receipt), ("alpha", dict(receipt, work_id="wrong")),
                         ("alpha", dict(receipt, entry_hash="0"*64)),
                         ("alpha", dict(receipt, sequence=999))]:
        response = second.post("/mcp", headers={"Authorization": f"Bearer {token}"},
            json={"jsonrpc": "2.0", "id": 1, "method":"tools/call",
                "params":{"name":"ck_checkpoints","arguments":{"scope_id":scope,"receipt":wrong}}})
        assert "error" in response.json()
    assert ledger.read_recent()["count"] == 102
    denied = _call(second, token, "ck_run", {"instruction": "scope mismatch", "scope_id": "alpha",
                    "tool_name": "iris_state", "arguments": {"scope_id": "beta"}})
    assert denied["status"] == "BLOCKED_PERMISSION"
    assert denied["action_result"]["error"] == "CK_TOOL_SCOPE_MISMATCH"
    assert second.post("/mcp", json={"jsonrpc":"2.0", "id":1, "method":"tools/list"}).status_code == 401


def test_work_id_readback_rejects_ambiguous_owner_records_without_new_action(tmp_path):
    import pytest
    from continuity_kernel.state import CheckpointLedger
    from iris_core_runtime.errors import RuntimeGuardError

    ledger = CheckpointLedger(tmp_path, "alpha")
    ledger.save_checkpoint({"scope_id": "alpha", "work_id": "same"})
    ledger.save_checkpoint({"scope_id": "alpha", "work_id": "same"})
    with pytest.raises(RuntimeGuardError, match="CK_WORK_RECEIPT_AMBIGUOUS"):
        ledger.read_work_checkpoint("same")
    with pytest.raises(RuntimeGuardError, match="CK_WORK_ID_INVALID"):
        ledger.read_work_checkpoint(" ")
    assert ledger.read_recent()["count"] == 2


def test_remote_work_id_readback_resolves_in_one_verified_owner_snapshot():
    from continuity_kernel.storage import SupabaseHttpCheckpointLedger
    from continuity_kernel.state import GENESIS_HASH, checkpoint_receipt

    record = {
        "scope_id": "alpha", "sequence": 1, "created_at": "2026-12-29T00:00:00Z",
        "previous_hash": GENESIS_HASH, "entry_hash": "a" * 64,
        "checkpoint": {"scope_id": "alpha", "work_id": "gha-123", "action_result": {"status": "SUCCESS"}},
    }

    class OwnerStub:
        def __init__(self):
            self.calls = []

        def request(self, method, path):
            self.calls.append((method, path))
            return {"scope_id": "alpha", "verification": {"valid": True, "count": 1, "head": "a" * 64},
                    "records": [record]}

    owner = OwnerStub()
    ledger = SupabaseHttpCheckpointLedger("alpha", client=owner)
    recovered = ledger.read_work_checkpoint("gha-123")
    assert recovered["lookup_status"] == "OWNER_RECORD_MATCHED"
    assert recovered["receipt"] == checkpoint_receipt("alpha", record)
    assert recovered["record"] == record
    assert owner.calls == [("GET", "/ck-checkpoints/alpha")]
    missing = ledger.read_work_checkpoint("gha-999")
    assert missing["lookup_status"] == "OWNER_RECORD_NOT_FOUND"
    assert "record" not in missing and owner.calls == [("GET", "/ck-checkpoints/alpha")] * 2
