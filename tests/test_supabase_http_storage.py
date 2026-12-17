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
        return FakeResponse({"verification": {"valid": True, "entries": 1, "head": "abc"}, "entries": [{"event_type": "TEST"}]})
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
