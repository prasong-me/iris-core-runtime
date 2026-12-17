from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .errors import DuplicateEvidenceError, RuntimeGuardError
from .evidence import GENESIS_HASH, EvidenceLedger, canonical_json, digest
from .security import exclusive_lock, jailed_path


class PostgresEvidenceLedger:
    """Append-only hash-chain ledger backed by Supabase/PostgreSQL."""

    def __init__(self, database_url: str, scope_id: str, connect_fn: Any | None = None):
        if not database_url or not database_url.strip():
            raise RuntimeGuardError("DATABASE_URL_REQUIRED_FOR_POSTGRES")
        self.database_url = database_url.strip()
        self.scope_id = scope_id
        self._connect_fn = connect_fn

    def _connect(self):
        if self._connect_fn is not None:
            return self._connect_fn(self.database_url)
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeGuardError(f"PSYCOPG_NOT_INSTALLED: {exc}") from exc
        return psycopg.connect(self.database_url)

    def _read_verify_rows(self, rows: list[tuple[Any, ...]]) -> tuple[list[dict[str, Any]], str, set[str]]:
        prev = GENESIS_HASH
        seen: set[str] = set()
        records: list[dict[str, Any]] = []
        for idx, row in enumerate(rows, 1):
            ts, event_type, prev_hash, entry_hash, payload_raw = row
            payload = json.loads(payload_raw) if isinstance(payload_raw, str) else payload_raw
            core = {"ts": ts, "event_type": event_type, "prev_hash": prev_hash, "payload": payload}
            if prev_hash != prev or entry_hash != digest(canonical_json(core)):
                raise RuntimeGuardError(f"LEDGER_CHAIN_INVALID_ROW_{idx}")
            evidence_id = payload.get("evidence_id") if isinstance(payload, dict) else None
            if evidence_id:
                if evidence_id in seen:
                    raise RuntimeGuardError(f"LEDGER_DUPLICATE_EVIDENCE_ID:{evidence_id}")
                seen.add(evidence_id)
            prev = entry_hash
            records.append({**core, "entry_hash": entry_hash})
        return records, prev, seen

    def append(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise TypeError("payload must be a dict")
        evidence_id = payload.get("evidence_id")
        if not isinstance(evidence_id, str) or not evidence_id.strip():
            raise RuntimeGuardError("EVIDENCE_ID_REQUIRED")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (self.scope_id,))
                cur.execute(
                    "SELECT ts, event_type, prev_hash, entry_hash, payload "
                    "FROM public.iris_evidence_ledger WHERE scope_id = %s ORDER BY id ASC",
                    (self.scope_id,),
                )
                rows = cur.fetchall()
                _, prev, seen = self._read_verify_rows(rows)
                if evidence_id in seen:
                    raise DuplicateEvidenceError(f"DUPLICATE_EVIDENCE_ID:{evidence_id}")
                core = {
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "event_type": event_type,
                    "prev_hash": prev,
                    "payload": payload,
                }
                entry_hash = digest(canonical_json(core))
                cur.execute(
                    "INSERT INTO public.iris_evidence_ledger "
                    "(scope_id, evidence_id, ts, event_type, prev_hash, entry_hash, payload) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)",
                    (
                        self.scope_id,
                        evidence_id,
                        core["ts"],
                        event_type,
                        prev,
                        entry_hash,
                        json.dumps(payload, ensure_ascii=False),
                    ),
                )
            conn.commit()
        return {**core, "entry_hash": entry_hash}

    def verify(self) -> dict[str, Any]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT ts, event_type, prev_hash, entry_hash, payload "
                    "FROM public.iris_evidence_ledger WHERE scope_id = %s ORDER BY id ASC",
                    (self.scope_id,),
                )
                rows = cur.fetchall()
        records, _, _ = self._read_verify_rows(rows)
        return {
            "valid": True,
            "entries": len(records),
            "head": records[-1]["entry_hash"] if records else GENESIS_HASH,
        }

    def read_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        capped = max(1, min(limit, 100))
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT ts, event_type, prev_hash, entry_hash, payload "
                    "FROM public.iris_evidence_ledger WHERE scope_id = %s ORDER BY id ASC",
                    (self.scope_id,),
                )
                rows = cur.fetchall()
        records, _, _ = self._read_verify_rows(rows)
        return records[-capped:]


class FileSummaryStore:
    """Path-jailed JSONL rolling summary store for local/test mode."""

    def __init__(self, workspace: Path):
        self.root = workspace.resolve()
        self.path = jailed_path(self.root, "window_summaries.json")
        self.lock = jailed_path(self.root, ".summary.lock")

    def save_summary(
        self, scope_id: str, window_id: str, summary_text: str, artifact_refs: list[str]
    ) -> dict[str, Any]:
        with exclusive_lock(self.lock):
            items: dict[str, dict[str, Any]] = {}
            if self.path.exists():
                items = json.loads(self.path.read_text(encoding="utf-8"))
            record = {
                "scope_id": scope_id,
                "window_id": window_id,
                "summary_text": summary_text,
                "artifact_refs": artifact_refs,
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            items[window_id] = record
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            return record

    def list_summaries(self, scope_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with exclusive_lock(self.lock):
            if not self.path.exists():
                return []
            items = json.loads(self.path.read_text(encoding="utf-8"))
            records = list(items.values())
            return records[-max(1, min(limit, 100)) :]


class PostgresSummaryStore:
    """Rolling window summary store backed by Supabase/PostgreSQL."""

    def __init__(self, database_url: str, connect_fn: Any | None = None):
        if not database_url or not database_url.strip():
            raise RuntimeGuardError("DATABASE_URL_REQUIRED_FOR_POSTGRES")
        self.database_url = database_url.strip()
        self._connect_fn = connect_fn

    def _connect(self):
        if self._connect_fn is not None:
            return self._connect_fn(self.database_url)
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeGuardError(f"PSYCOPG_NOT_INSTALLED: {exc}") from exc
        return psycopg.connect(self.database_url)

    def save_summary(
        self, scope_id: str, window_id: str, summary_text: str, artifact_refs: list[str]
    ) -> dict[str, Any]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO public.iris_window_summaries "
                    "(scope_id, window_id, summary_text, artifact_refs) "
                    "VALUES (%s, %s, %s, %s::jsonb) "
                    "ON CONFLICT (scope_id, window_id) DO UPDATE SET "
                    "summary_text = EXCLUDED.summary_text, artifact_refs = EXCLUDED.artifact_refs",
                    (scope_id, window_id, summary_text, json.dumps(artifact_refs, ensure_ascii=False)),
                )
            conn.commit()
        return {
            "scope_id": scope_id,
            "window_id": window_id,
            "summary_text": summary_text,
            "artifact_refs": artifact_refs,
        }

    def list_summaries(self, scope_id: str, limit: int = 20) -> list[dict[str, Any]]:
        capped = max(1, min(limit, 100))
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT scope_id, window_id, summary_text, artifact_refs, created_at "
                    "FROM public.iris_window_summaries WHERE scope_id = %s ORDER BY id DESC LIMIT %s",
                    (scope_id, capped),
                )
                rows = cur.fetchall()
        results = []
        for s_id, w_id, text, refs_raw, created_at in reversed(rows):
            refs = json.loads(refs_raw) if isinstance(refs_raw, str) else refs_raw
            results.append({
                "scope_id": s_id,
                "window_id": w_id,
                "summary_text": text,
                "artifact_refs": refs,
                "created_at": str(created_at),
            })
        return results


def resolve_storage_mode() -> str:
    mode = os.getenv("IRIS_STORAGE_BACKEND", "auto").strip().lower()
    if mode not in {"auto", "file", "postgres", "supabase_http"}:
        raise RuntimeGuardError(f"INVALID_STORAGE_BACKEND: {mode}")
    return mode


def storage_backend_name(store: Any) -> str:
    if getattr(store, "backend", None):
        return str(store.backend)
    return "postgres" if isinstance(store, (PostgresEvidenceLedger, PostgresSummaryStore)) else "file"


def _http_stores():
    from .supabase_http import SupabaseHttpClient, SupabaseHttpEvidenceLedger, SupabaseHttpSummaryStore
    client = SupabaseHttpClient()
    return client, SupabaseHttpEvidenceLedger, SupabaseHttpSummaryStore


def get_ledger(scoped_workspace: Path, scope_id: str):
    mode = resolve_storage_mode()
    db_url = os.getenv("DATABASE_URL", "").strip()
    if mode == "supabase_http":
        client, ledger_type, _ = _http_stores()
        return ledger_type(scope_id, client)
    if mode == "postgres":
        if not db_url:
            raise RuntimeGuardError("DATABASE_URL_REQUIRED_FOR_POSTGRES")
        return PostgresEvidenceLedger(db_url, scope_id)
    if mode == "auto":
        if os.getenv("IRIS_SUPABASE_GATEWAY_URL") and os.getenv("IRIS_SUPABASE_GATEWAY_TOKEN"):
            client, ledger_type, _ = _http_stores()
            return ledger_type(scope_id, client)
        if db_url:
            return PostgresEvidenceLedger(db_url, scope_id)
    return EvidenceLedger(scoped_workspace)


def get_summary_store(scoped_workspace: Path):
    mode = resolve_storage_mode()
    db_url = os.getenv("DATABASE_URL", "").strip()
    if mode == "supabase_http":
        client, _, summary_type = _http_stores()
        return summary_type(client)
    if mode == "postgres":
        if not db_url:
            raise RuntimeGuardError("DATABASE_URL_REQUIRED_FOR_POSTGRES")
        return PostgresSummaryStore(db_url)
    if mode == "auto":
        if os.getenv("IRIS_SUPABASE_GATEWAY_URL") and os.getenv("IRIS_SUPABASE_GATEWAY_TOKEN"):
            client, _, summary_type = _http_stores()
            return summary_type(client)
        if db_url:
            return PostgresSummaryStore(db_url)
    return FileSummaryStore(scoped_workspace)
