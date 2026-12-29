"""Continuity Kernel storage adapters.

The remote adapter reuses the existing IRIS Supabase HTTP client and Runtime
Gateway credentials, but writes only to the dedicated CK checkpoint resource.
"""
from __future__ import annotations

import re
from dataclasses import asdict, is_dataclass
from typing import Any
from urllib.parse import quote

from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.supabase_http import SupabaseHttpClient

from .state import (
    GENESIS_HASH, checkpoint_receipt, checkpoint_window, find_work_receipt,
    resolve_checkpoint, resolve_work_checkpoint,
)


class SupabaseHttpCheckpointLedger:
    """Append-only CK checkpoint store on the existing Runtime Gateway."""

    backend = "supabase_http"

    def __init__(self, scope_id: str, client: SupabaseHttpClient | None = None):
        if not scope_id or len(scope_id) > 64 or ".." in scope_id:
            raise RuntimeGuardError("INVALID_CK_SCOPE_ID")
        self.scope_id = scope_id
        self.client = client or SupabaseHttpClient()
        self.path = "/ck-checkpoints/" + quote(scope_id, safe="")

    def save_checkpoint(self, checkpoint: Any) -> dict[str, Any]:
        payload = asdict(checkpoint) if is_dataclass(checkpoint) else checkpoint
        if not isinstance(payload, dict):
            raise RuntimeGuardError("CK_CHECKPOINT_OBJECT_REQUIRED")
        if payload.get("scope_id", self.scope_id) != self.scope_id:
            raise RuntimeGuardError("CK_CHECKPOINT_SCOPE_MISMATCH")
        result = self.client.request("POST", self.path, {"checkpoint": payload})
        required = ("sequence", "created_at", "previous_hash", "checkpoint", "entry_hash")
        if (not isinstance(result, dict) or any(key not in result for key in required)
                or result.get("scope_id") != self.scope_id
                or result.get("checkpoint") != payload
                or type(result.get("sequence")) is not int or result["sequence"] < 1
                or not isinstance(result.get("entry_hash"), str)
                or re.fullmatch(r"[0-9a-f]{64}", result["entry_hash"]) is None):
            raise RuntimeGuardError("SUPABASE_CK_CHECKPOINT_WRITE_FAILED")
        return {"status": "SAVED", **checkpoint_receipt(self.scope_id, result)}

    def _read_verified(self):
        result = self.client.request("GET", self.path)
        verification = result.get("verification")
        records = result.get("records")
        if (result.get("scope_id") != self.scope_id or not isinstance(verification, dict)
                or verification.get("valid") is not True or not isinstance(records, list)):
            raise RuntimeGuardError("SUPABASE_CK_CHECKPOINT_READ_FAILED")

        # The existing Gateway verifies every record inside PostgreSQL with the
        # same canonical JSON function used by its atomic append RPC. Recheck the
        # returned sequence/linkage and verification envelope at this boundary.
        # Do not reserialize JSONB numbers in Python: PostgreSQL JSONB numeric
        # formatting is not byte-identical to Python's float serializer.
        previous = GENESIS_HASH
        for expected_sequence, record in enumerate(records, 1):
            if not isinstance(record, dict):
                raise RuntimeGuardError(f"SUPABASE_CK_CHECKPOINT_RECORD_INVALID_SEQUENCE_{expected_sequence}")
            entry_hash = record.get("entry_hash")
            if (record.get("scope_id") != self.scope_id
                    or not isinstance(record.get("checkpoint"), dict)
                    or record["checkpoint"].get("scope_id", self.scope_id) != self.scope_id
                    or record.get("sequence") != expected_sequence
                    or record.get("previous_hash") != previous
                    or not isinstance(entry_hash, str)
                    or re.fullmatch(r"[0-9a-f]{64}", entry_hash) is None):
                raise RuntimeGuardError(f"SUPABASE_CK_CHECKPOINT_CHAIN_INVALID_SEQUENCE_{expected_sequence}")
            previous = entry_hash

        if (type(verification.get("count")) is not int
                or verification["count"] != len(records) or verification.get("head") != previous):
            raise RuntimeGuardError("SUPABASE_CK_CHECKPOINT_VERIFICATION_MISMATCH")
        return records

    def read_recent(self, limit: int = 20) -> dict[str, Any]:
        return checkpoint_window(self.scope_id, self._read_verified(), limit)

    def read_checkpoint(self, receipt: dict[str, Any]):
        return resolve_checkpoint(self.scope_id, self._read_verified(), receipt)

    def find_work_receipt(self, work_id: str):
        """Recovery only: absence is established from the complete owner chain."""
        records = self._read_verified()
        return find_work_receipt(self.scope_id, records, work_id)

    def read_work_checkpoint(self, work_id: str):
        # Match and resolve from one owner-verified snapshot, never two queries.
        return resolve_work_checkpoint(self.scope_id, self._read_verified(), work_id)
