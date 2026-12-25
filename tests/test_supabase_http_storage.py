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


def test_partial_gateway_auto_fails_closed(monkeypatch,tmp_path):
    import pytest
    from iris_core_runtime.storage import get_ledger
    from iris_core_runtime.errors import RuntimeGuardError
    monkeypatch.setenv('IRIS_STORAGE_BACKEND','auto');monkeypatch.setenv('IRIS_SUPABASE_GATEWAY_URL','https://example.invalid');monkeypatch.delenv('IRIS_SUPABASE_GATEWAY_TOKEN',raising=False)
    with pytest.raises(RuntimeGuardError,match='CONFIG_REQUIRED') as e:get_ledger(tmp_path,'default')
    assert 'example.invalid' not in str(e.value) and '"token_configured": false' in str(e.value)


def test_gateway_errors_do_not_leak_upstream(monkeypatch):
    import pytest,io
    from urllib.error import HTTPError,URLError
    from iris_core_runtime.errors import RuntimeGuardError
    def err(request,timeout):raise HTTPError(request.full_url,403,'secret',{},io.BytesIO(b'test-token https://example.invalid'))
    monkeypatch.setattr('iris_core_runtime.supabase_http.urlopen',err)
    client=SupabaseHttpClient('https://example.invalid','test-token')
    with pytest.raises(RuntimeGuardError,match='HTTP_403') as e:client.request('GET','/ledger/x')
    assert 'test-token' not in str(e.value) and 'example.invalid' not in str(e.value)
