from dataclasses import asdict
import json
from types import SimpleNamespace

import pytest

from continuity_kernel.runtime import actions_adapter as a
from continuity_kernel.state import CheckpointLedger
from continuity_kernel.storage import SupabaseHttpCheckpointLedger
from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.supabase_http import ACTIONS_GATEWAY_URL, SupabaseHttpClient


def test_actions_receipt_resume_does_not_execute_again(tmp_path, monkeypatch):
    # Remote-shaped owner store fixture. Actual GitHub workflow verifies live Gateway.
    owner = CheckpointLedger(tmp_path / "owner", a.SCOPE)
    calls = []
    class Store:
        backend = "supabase_http"
        def find_work_receipt(self, work_id):
            records = owner.read_recent(100)["records"]
            matches = [r for r in records if r["checkpoint"]["work_id"] == work_id]
            return ({k: matches[0][k] for k in ("sequence", "entry_hash")} |
                    {"scope_id": a.SCOPE, "work_id": work_id}) if matches else None
        def read_checkpoint(self, receipt):
            return owner.read_checkpoint(receipt)
    store = Store()
    from continuity_kernel.contracts import ActionResult, VerificationResult
    def run(**options):
        calls.append(options)
        action = ActionResult("SUCCESS", tool_name="iris_state", data={
            "scope_id": a.SCOPE, "storage_backend": "supabase_http",
            "ledger": {"valid": True, "entries": 0, "head": "0" * 64},
            "returned_count": 0, "complete": True})
        saved = owner.save_checkpoint({"scope_id": a.SCOPE, "work_id": options["work_id"],
            "status": "EXECUTED_UNVERIFIED", "action_result": asdict(action),
            "verification": asdict(VerificationResult("NOT_CONFIGURED"))})
        receipt = {k: saved[k] for k in ("scope_id", "work_id", "sequence", "entry_hash")}
        return SimpleNamespace(action_result=action, handoff={"receipt": receipt,
            "readback_status": "OWNER_RECORD_MATCHED"})
    monkeypatch.setattr(a, "build_kernel", lambda *args: SimpleNamespace(state_store=store, run=run))
    first = a.run_operation("read-state", "123", tmp_path / "runner1")
    second = a.run_operation("read-state", "123", tmp_path / "runner2")
    assert first["execution"] == "EXECUTED_AND_OWNER_RECORDED"
    assert second["execution"] == "RESUMED_OWNER_RECORD_NO_REEXECUTION"
    assert first["receipt"] == second["receipt"] and len(calls) == 1
    assert first["action_sha256"] == second["action_sha256"]
    assert a.read_owner(store, first["receipt"], first["action_sha256"])["owner_observation"]["complete"]
    with pytest.raises(RuntimeGuardError, match="ACTION_RESULT_MISMATCH"):
        a.read_owner(store, first["receipt"], "bad")
    with pytest.raises(RuntimeGuardError, match="EXISTING_WORK_ROUTE_MISMATCH"):
        a.run_operation("resume-reconstruct", "123", tmp_path)
    assert owner.read_recent()["count"] == 1


def test_actions_client_uses_only_existing_gateway(monkeypatch):
    monkeypatch.setenv("IRIS_GITHUB_ACTIONS_OIDC_TOKEN", "short-lived")
    monkeypatch.delenv("IRIS_SUPABASE_GATEWAY_TOKEN", raising=False)
    client = SupabaseHttpClient(ACTIONS_GATEWAY_URL)
    assert client.actions_oidc == "short-lived" and not client.token
    with pytest.raises(RuntimeGuardError, match="IDENTITY_MISMATCH"):
        SupabaseHttpClient("https://example.invalid")
    with pytest.raises(RuntimeGuardError, match="IDENTITY_MISMATCH"):
        SupabaseHttpClient(ACTIONS_GATEWAY_URL, token="legacy")
    captured = {}
    class Resp:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return b'{}'
    def request(req, **kwargs):
        captured.update({k.lower(): v for k, v in req.header_items()})
        return Resp()
    monkeypatch.setattr("iris_core_runtime.supabase_http.urlopen", request)
    client.request("GET", "/ck-checkpoints/github-actions-runtime")
    assert captured["x-iris-actions-oidc"] == "short-lived"
    assert "x-iris-runtime-token" not in captured


def test_actions_find_requires_complete_owner_chain(monkeypatch):
    client = SimpleNamespace()
    ledger = SupabaseHttpCheckpointLedger(a.SCOPE, client)
    row = {"sequence": 1, "entry_hash": "a" * 64, "checkpoint": {"work_id": "gha-100"}}
    monkeypatch.setattr(ledger, "_read_verified", lambda: [row])
    assert ledger.find_work_receipt("gha-100")["sequence"] == 1
    assert ledger.find_work_receipt("gha-101") is None
    monkeypatch.setattr(ledger, "_read_verified", lambda: [row, row])
    with pytest.raises(RuntimeGuardError, match="AMBIGUOUS"):
        ledger.find_work_receipt("gha-100")

def test_owner_receipt_delivery_excludes_every_extra_field():
    receipt = {"scope_id": a.SCOPE, "work_id": "gha-123", "sequence": 1,
               "entry_hash": "b" * 64, "raw_record": "not public"}
    result = {"receipt": receipt, "action_sha256": "c" * 64,
              "workflow_status": "EXECUTED_UNVERIFIED", "action_status": "SUCCESS",
              "independent_verifier": "NOT_CONFIGURED", "valid": True, "count": 1,
              "head": "b" * 64, "execution": "RESUMED_OWNER_RECORD_NO_REEXECUTION",
              "run_url": "https://github.com/prasong-me/iris-core-runtime/actions/runs/123",
              "commit": "d" * 40, "job": "owner-readback",
              "owner_observation": {"records": ["not public"]},
              "token": "not public", "future_field": "not public"}
    delivery = a.receipt_delivery(result)
    assert json.loads(json.dumps(delivery)) == delivery
    assert delivery["receipt"] == {k: receipt[k] for k in
                                   ("scope_id", "work_id", "sequence", "entry_hash")}
    assert delivery["action_sha256"] == result["action_sha256"]
    assert delivery["workflow_status"] == "EXECUTED_UNVERIFIED"
    assert set(delivery) == {"receipt", "action_sha256", "workflow_status", "action_status",
                             "independent_verifier", "valid", "count", "head", "execution",
                             "run_url", "commit", "job"}
    assert "not public" not in json.dumps(delivery)
