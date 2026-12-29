"""Separate append-only CK checkpoint ledger; never writes to IRIS ledger tables."""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from iris_core_runtime.security import exclusive_lock, jailed_path
from iris_core_runtime.errors import RuntimeGuardError


GENESIS_HASH = "0" * 64


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def checkpoint_receipt(scope_id: str, record: dict[str, Any]) -> dict[str, Any]:
    return {"scope_id": scope_id, "work_id": record["checkpoint"].get("work_id"),
            "sequence": record["sequence"], "entry_hash": record["entry_hash"]}


def resolve_checkpoint(scope_id: str, records: list[dict[str, Any]], receipt: dict[str, Any]):
    """Resolve an exact owner record, never infer from work id or recent-window absence."""
    if (not isinstance(receipt, dict) or receipt.get("scope_id") != scope_id
            or type(receipt.get("sequence")) is not int or receipt["sequence"] < 1
            or not isinstance(receipt.get("work_id"), str) or not receipt["work_id"]
            or not isinstance(receipt.get("entry_hash"), str)
            or len(receipt["entry_hash"]) != 64):
        raise RuntimeGuardError("CK_CHECKPOINT_RECEIPT_INVALID")
    sequence = receipt["sequence"]
    if sequence > len(records):
        raise RuntimeGuardError("CK_CHECKPOINT_RECEIPT_UNAVAILABLE")
    record = records[sequence - 1]
    expected = checkpoint_receipt(scope_id, record)
    if any(receipt.get(key) != value for key, value in expected.items()):
        raise RuntimeGuardError("CK_CHECKPOINT_RECEIPT_MISMATCH")
    return {"receipt": expected, "record": record, "valid": True,
            "count": len(records), "head": records[-1]["entry_hash"]}


def find_work_receipt(scope_id: str, records: list[dict[str, Any]], work_id: str):
    """Resolve a unique work ID against a complete verified owner snapshot."""
    if not isinstance(work_id, str) or not work_id.strip() or len(work_id) > 160:
        raise RuntimeGuardError("CK_WORK_ID_INVALID")
    matches = [record for record in records if record["checkpoint"].get("work_id") == work_id]
    if len(matches) > 1:
        raise RuntimeGuardError("CK_WORK_RECEIPT_AMBIGUOUS")
    return checkpoint_receipt(scope_id, matches[0]) if matches else None


def resolve_work_checkpoint(scope_id: str, records: list[dict[str, Any]], work_id: str):
    """Read existing owner data only. No observation authorizes reexecution."""
    receipt = find_work_receipt(scope_id, records, work_id)
    if receipt is None:
        return {"lookup_status": "OWNER_RECORD_NOT_FOUND", "scope_id": scope_id,
                "work_id": work_id, "valid": True, "count": len(records),
                "head": records[-1]["entry_hash"] if records else GENESIS_HASH}
    return {"lookup_status": "OWNER_RECORD_MATCHED",
            **resolve_checkpoint(scope_id, records, receipt)}


def checkpoint_window(scope_id: str, records: list[dict[str, Any]], limit: int):
    window = records[-max(1, min(int(limit), 100)):]
    return {"scope_id": scope_id, "valid": True, "count": len(records),
            "head": records[-1]["entry_hash"] if records else GENESIS_HASH,
            "records": window, "returned_count": len(window),
            "complete": len(window) == len(records)}


class CheckpointLedger:
    backend = "local_jsonl"

    def __init__(self, workspace: Path, scope_id: str = "default"):
        self.scope_id = scope_id
        self.root = workspace.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = jailed_path(self.root, "checkpoints.jsonl")
        self.lock_path = jailed_path(self.root, ".checkpoints.lock")

    def _read_verified(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        previous = GENESIS_HASH
        records = []
        for line_number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            record = json.loads(line)
            core = {key: record[key] for key in ("sequence", "created_at", "previous_hash", "checkpoint")}
            expected = hashlib.sha256(canonical_json(core).encode("utf-8")).hexdigest()
            if (record.get("sequence") != len(records) + 1
                    or record.get("previous_hash") != previous or record.get("entry_hash") != expected
                    or record["checkpoint"].get("scope_id", self.scope_id) != self.scope_id):
                raise ValueError(f"CK_CHECKPOINT_CHAIN_INVALID_LINE_{line_number}")
            previous = expected
            records.append(record)
        return records

    def save_checkpoint(self, checkpoint) -> dict[str, Any]:
        payload = asdict(checkpoint) if hasattr(checkpoint, "__dataclass_fields__") else checkpoint
        if payload.get("scope_id", self.scope_id) != self.scope_id:
            raise RuntimeGuardError("CK_CHECKPOINT_SCOPE_MISMATCH")
        with exclusive_lock(self.lock_path):
            records = self._read_verified()
            previous = records[-1]["entry_hash"] if records else GENESIS_HASH
            core = {
                "sequence": len(records) + 1,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "previous_hash": previous,
                "checkpoint": payload,
            }
            entry_hash = hashlib.sha256(canonical_json(core).encode("utf-8")).hexdigest()
            record = {**core, "entry_hash": entry_hash}
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(canonical_json(record) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            return {"status": "SAVED", **checkpoint_receipt(self.scope_id, record)}

    def read_recent(self, limit: int = 20) -> dict[str, Any]:
        with exclusive_lock(self.lock_path):
            records = self._read_verified()
        return checkpoint_window(self.scope_id, records, limit)

    def read_checkpoint(self, receipt: dict[str, Any]):
        with exclusive_lock(self.lock_path):
            records = self._read_verified()
        return resolve_checkpoint(self.scope_id, records, receipt)

    def read_work_checkpoint(self, work_id: str):
        with exclusive_lock(self.lock_path):
            records = self._read_verified()
        return resolve_work_checkpoint(self.scope_id, records, work_id)


def get_checkpoint_ledger(workspace: Path, scope_id: str = "default"):
    """Select CK persistence independently from IRIS_STORAGE_BACKEND.

    Local JSONL remains the default for development and persistent Vercel Drive.
    Production must explicitly select supabase_http; missing Gateway credentials
    fail closed through the existing SupabaseHttpClient.
    """
    backend = os.getenv("CK_STORAGE_BACKEND", "local_jsonl").strip().lower()
    if backend == "local_jsonl":
        return CheckpointLedger(workspace, scope_id)
    if backend == "supabase_http":
        from .storage import SupabaseHttpCheckpointLedger
        return SupabaseHttpCheckpointLedger(scope_id)
    raise ValueError(f"INVALID_CK_STORAGE_BACKEND: {backend}")
