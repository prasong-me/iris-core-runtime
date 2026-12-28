import json

from iris_core_runtime.supabase_http import SupabaseHttpClient, SupabaseHttpEvidenceLedger, SupabaseHttpSummaryStore


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


def test_http_ledger_append_verify_and_read(monkeypatch):
    calls = []
    def fake_urlopen(request, timeout):
        calls.append((request.method, request.full_url, request.headers.get("X-iris-runtime-token"), timeout))
        if request.method == "POST":
            return FakeResponse({"duplicate": False, "entry_hash": "abc"})
        return FakeResponse({"scope_id": "scope-1", "verification": {"valid": True, "entries": 1, "head": "a"*64}, "entries": [{"scope_id": "scope-1", "event_type": "TEST", "entry_hash": "a"*64, "prev_hash": "0"*64}]})
    monkeypatch.setattr("iris_core_runtime.supabase_http.urlopen", fake_urlopen)
    client = SupabaseHttpClient("https://example.supabase.co/functions/v1/iris-runtime-gateway", "test-token")
    ledger = SupabaseHttpEvidenceLedger("scope-1", client)
    assert ledger.append("TEST", {"evidence_id": "ev-1"})["entry_hash"] == "abc"
    assert ledger.verify()["valid"] is True
    assert ledger.read_recent(1)[0]["event_type"] == "TEST"
    assert all(call[2] == "test-token" for call in calls)


def test_http_summary_store_roundtrip(monkeypatch):
    def fake_urlopen(request, timeout):
        if request.method == "POST":
            return FakeResponse({"scope_id": "scope-1", "window_id": "win-1", "summary_text": "saved"})
        return FakeResponse({"summaries": [{"window_id": "win-1"}]})
    monkeypatch.setattr("iris_core_runtime.supabase_http.urlopen", fake_urlopen)
    store = SupabaseHttpSummaryStore(SupabaseHttpClient("https://example.supabase.co/functions/v1/iris-runtime-gateway", "test-token"))
    assert store.save_summary("scope-1", "win-1", "saved", [])["summary_text"] == "saved"
    assert store.list_summaries("scope-1")[0]["window_id"] == "win-1"


def test_ck_http_checkpoint_chain_survives_new_store_instance(monkeypatch):
    import hashlib
    from urllib.parse import urlparse

    from continuity_kernel.state import GENESIS_HASH, canonical_json
    from continuity_kernel.storage import SupabaseHttpCheckpointLedger

    records = []
    calls = []

    def fake_urlopen(request, timeout):
        path = urlparse(request.full_url).path
        calls.append((request.method, path, request.headers.get("X-iris-runtime-token")))
        if path.endswith("/ck-checkpoints/scope-ck") and request.method == "POST":
            body = json.loads(request.data.decode())
            previous = records[-1]["entry_hash"] if records else GENESIS_HASH
            core = {
                "sequence": len(records) + 1,
                "created_at": f"2026-12-27T12:00:{len(records):02d}Z",
                "previous_hash": previous,
                "checkpoint": body["checkpoint"],
            }
            entry_hash = hashlib.sha256(canonical_json(core).encode()).hexdigest()
            record = {**core, "scope_id": "scope-ck", "entry_hash": entry_hash}
            records.append(record)
            return FakeResponse(record)
        if path.endswith("/ck-checkpoints/scope-ck") and request.method == "GET":
            previous = GENESIS_HASH
            for record in records:
                core = {key: record[key] for key in ("sequence", "created_at", "previous_hash", "checkpoint")}
                assert record["previous_hash"] == previous
                assert record["entry_hash"] == hashlib.sha256(canonical_json(core).encode()).hexdigest()
                previous = record["entry_hash"]
            return FakeResponse({
                "scope_id": "scope-ck",
                "verification": {"valid": True, "count": len(records), "head": previous},
                "records": records,
            })
        raise AssertionError(f"unexpected CK Gateway route: {request.method} {path}")

    monkeypatch.setattr("iris_core_runtime.supabase_http.urlopen", fake_urlopen)
    client = SupabaseHttpClient("https://example.supabase.co/functions/v1/iris-runtime-gateway", "test-token")
    first_instance = SupabaseHttpCheckpointLedger("scope-ck", client)
    first_instance.save_checkpoint({"work_id": "ck-1", "status": "SAVED"})
    first_instance.save_checkpoint({"work_id": "ck-2", "status": "SAVED", "scale": 1e-7})

    # Simulate process restart by constructing a fresh adapter instance.
    restarted_instance = SupabaseHttpCheckpointLedger("scope-ck", client)
    readback = restarted_instance.read_recent(100)
    assert readback["valid"] is True
    assert readback["count"] == 2
    assert [row["sequence"] for row in readback["records"]] == [1, 2]
    assert readback["records"][1]["previous_hash"] == readback["records"][0]["entry_hash"]
    assert all(path.endswith("/ck-checkpoints/scope-ck") for _, path, _ in calls)
    assert all(token == "test-token" for _, _, token in calls)


def test_ck_storage_backend_is_independent_from_iris_backend(monkeypatch, tmp_path):
    from continuity_kernel.state import CheckpointLedger, get_checkpoint_ledger

    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "supabase_http")
    monkeypatch.delenv("CK_STORAGE_BACKEND", raising=False)
    local = get_checkpoint_ledger(tmp_path, "scope-local")
    assert isinstance(local, CheckpointLedger)
    assert local.backend == "local_jsonl"
    assert local.path.name == "checkpoints.jsonl"

    monkeypatch.setenv("CK_STORAGE_BACKEND", "supabase_http")
    monkeypatch.setenv("IRIS_SUPABASE_GATEWAY_URL", "https://example.supabase.co/functions/v1/iris-runtime-gateway")
    monkeypatch.setenv("IRIS_SUPABASE_GATEWAY_TOKEN", "test-token")
    remote = get_checkpoint_ledger(tmp_path, "scope-remote")
    assert remote.backend == "supabase_http"
    assert remote.path.endswith("/ck-checkpoints/scope-remote")


def test_local_jsonl_checkpoint_chain_survives_new_ledger_instance(tmp_path):
    from continuity_kernel.state import CheckpointLedger

    first_instance = CheckpointLedger(tmp_path / "continuity-kernel")
    first_instance.save_checkpoint({"work_id": "local-1", "status": "SAVED"})
    first_instance.save_checkpoint({"work_id": "local-2", "status": "SAVED"})

    restarted_instance = CheckpointLedger(tmp_path / "continuity-kernel")
    result = restarted_instance.read_recent(100)
    assert result["valid"] is True
    assert result["count"] == 2
    assert [row["sequence"] for row in result["records"]] == [1, 2]
    assert result["records"][1]["previous_hash"] == result["records"][0]["entry_hash"]
    assert restarted_instance.path.name == "checkpoints.jsonl"


def test_ck_supabase_backend_fails_closed_without_existing_gateway_secrets(monkeypatch, tmp_path):
    import pytest
    from iris_core_runtime.errors import RuntimeGuardError
    from continuity_kernel.state import get_checkpoint_ledger

    monkeypatch.setenv("CK_STORAGE_BACKEND", "supabase_http")
    monkeypatch.delenv("IRIS_SUPABASE_GATEWAY_URL", raising=False)
    monkeypatch.delenv("IRIS_SUPABASE_GATEWAY_TOKEN", raising=False)
    with pytest.raises(RuntimeGuardError, match="SUPABASE_HTTP_GATEWAY_CONFIG_REQUIRED"):
        get_checkpoint_ledger(tmp_path, "scope-no-secret")
    assert not (tmp_path / "checkpoints.jsonl").exists()


def test_remote_checkpoint_scope_count_head_and_receipt_binding():
    import pytest
    from continuity_kernel.storage import SupabaseHttpCheckpointLedger
    from iris_core_runtime.errors import RuntimeGuardError
    record = {"scope_id": "alpha", "sequence": 1, "checkpoint": {"work_id": "first", "scope_id":"alpha"},
              "entry_hash": "a"*64, "previous_hash": "0"*64}
    envelope = {"scope_id": "alpha", "verification":{"valid":True,"count":1,"head":"a"*64},"records":[record]}
    class Gateway:
        def request(self, *_args): return envelope
    ledger = SupabaseHttpCheckpointLedger("alpha", Gateway())
    receipt = {"scope_id": "alpha","work_id":"first","sequence":1,"entry_hash":"a"*64}
    assert ledger.read_checkpoint(receipt)["record"] == record
    for target, key, bad in [(envelope,"scope_id","beta"),(record,"scope_id","beta"),
                             (envelope["verification"],"count",2),(envelope["verification"],"head","b"*64)]:
        old = target[key]
        target[key] = bad
        with pytest.raises(RuntimeGuardError):
            ledger.read_recent()
        target[key] = old
    with pytest.raises(RuntimeGuardError):
        ledger.read_checkpoint(dict(receipt, work_id="wrong"))


def test_iris_remote_snapshot_rejects_partial_and_wrong_scope():
    import pytest
    from iris_core_runtime.errors import RuntimeGuardError
    envelope = {"scope_id": "alpha","verification":{"valid":True,"entries":2,"head":"b"*64},
                "entries":[{"scope_id":"alpha","entry_hash":"b"*64,"prev_hash":"a"*64}]}
    class Gateway:
        def request(self, *_args): return envelope
    ledger = SupabaseHttpEvidenceLedger("alpha", Gateway())
    assert ledger.read_snapshot(1)[0]["entries"] == 2
    with pytest.raises(RuntimeGuardError):
        ledger.read_snapshot(2)
    envelope["entries"][0]["scope_id"] = "beta"
    with pytest.raises(RuntimeGuardError):
        ledger.read_snapshot(1)
