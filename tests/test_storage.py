import json

import pytest

from iris_core_runtime.errors import DuplicateEvidenceError, RuntimeGuardError
from iris_core_runtime.storage import PostgresEvidenceLedger, PostgresSummaryStore, get_ledger


class FakeCursor:
    def __init__(self, db):
        self.db = db
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=()):
        if sql.startswith("SELECT pg_advisory_xact_lock"):
            self.db["locks"].append(params[0])
        elif "FROM public.iris_evidence_ledger" in sql:
            scope_id = params[0]
            self.rows = [
                (r["ts"], r["event_type"], r["prev_hash"], r["entry_hash"], r["payload"])
                for r in self.db["ledger"]
                if r["scope_id"] == scope_id
            ]
        elif sql.startswith("INSERT INTO public.iris_evidence_ledger"):
            scope_id, evidence_id, ts, event_type, prev_hash, entry_hash, payload = params
            self.db["ledger"].append(
                {
                    "scope_id": scope_id,
                    "evidence_id": evidence_id,
                    "ts": ts,
                    "event_type": event_type,
                    "prev_hash": prev_hash,
                    "entry_hash": entry_hash,
                    "payload": json.loads(payload),
                }
            )
        elif sql.startswith("INSERT INTO public.iris_window_summaries"):
            scope_id, window_id, summary_text, artifact_refs = params
            self.db["summaries"][(scope_id, window_id)] = {
                "scope_id": scope_id,
                "window_id": window_id,
                "summary_text": summary_text,
                "artifact_refs": json.loads(artifact_refs),
                "created_at": "2026-12-13T00:00:00Z",
            }
        elif "FROM public.iris_window_summaries" in sql:
            scope_id, limit = params
            matched = [v for (s, _), v in self.db["summaries"].items() if s == scope_id]
            self.rows = [
                (m["scope_id"], m["window_id"], m["summary_text"], m["artifact_refs"], m["created_at"])
                for m in reversed(matched[-limit:])
            ]

    def fetchall(self):
        return self.rows


class FakeConn:
    def __init__(self, db):
        self.db = db
        self.committed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return FakeCursor(self.db)

    def commit(self):
        self.committed = True


def test_postgres_mode_requires_database_url(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "postgres")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeGuardError, match="DATABASE_URL_REQUIRED_FOR_POSTGRES"):
        get_ledger(tmp_path, "default")


def test_postgres_ledger_append_verify_and_duplicate_rejected():
    db = {"ledger": [], "summaries": {}, "locks": []}
    ledger = PostgresEvidenceLedger("postgresql://fake/db", "scope-1", connect_fn=lambda _: FakeConn(db))
    rec1 = ledger.append("DISPATCH", {"evidence_id": "ev-1", "ok": True})
    rec2 = ledger.append("DISPATCH", {"evidence_id": "ev-2", "ok": False})
    assert rec2["prev_hash"] == rec1["entry_hash"]
    assert db["locks"] == ["scope-1", "scope-1"]
    assert ledger.verify()["entries"] == 2
    assert len(ledger.read_recent(1)) == 1
    with pytest.raises(DuplicateEvidenceError):
        ledger.append("DISPATCH", {"evidence_id": "ev-1"})


def test_postgres_summary_store_upsert_and_list():
    db = {"ledger": [], "summaries": {}, "locks": []}
    store = PostgresSummaryStore("postgresql://fake/db", connect_fn=lambda _: FakeConn(db))
    store.save_summary("scope-1", "win-1", "Initial summary", ["a.py"])
    store.save_summary("scope-1", "win-1", "Updated summary", ["a.py", "b.py"])
    items = store.list_summaries("scope-1")
    assert len(items) == 1
    assert items[0]["summary_text"] == "Updated summary"
    assert items[0]["artifact_refs"] == ["a.py", "b.py"]
