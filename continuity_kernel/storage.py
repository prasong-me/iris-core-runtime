"""Continuity Kernel storage adapters.

The remote adapter reuses the existing IRIS Supabase HTTP client and Runtime
Gateway credentials, but writes only to the dedicated CK checkpoint resource.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, is_dataclass
from typing import Any
from urllib.parse import quote

from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.supabase_http import SupabaseHttpClient

from .state import GENESIS_HASH, canonical_json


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
        result = self.client.request("POST", self.path, {"checkpoint": payload})
        required = ("sequence", "created_at", "previous_hash", "checkpoint", "entry_hash")
        if any(key not in result for key in required):
            raise RuntimeGuardError("SUPABASE_CK_CHECKPOINT_WRITE_FAILED")
        return {"status": "SAVED", "sequence": result["sequence"], "entry_hash": result["entry_hash"]}

    def read_recent(self, limit: int = 20) -> dict[str, Any]:
        capped = max(1, min(int(limit), 100))
        result = self.client.request("GET", self.path)
        verification = result.get("verification")
        records = result.get("records")
        if not isinstance(verification, dict) or verification.get("valid") is not True or not isinstance(records, list):
            raise RuntimeGuardError("SUPABASE_CK_CHECKPOINT_READ_FAILED")

        # The Gateway returns the complete chain. Verify it again at the client
        # boundary so a partial or altered response cannot be accepted silently.
        previous = GENESIS_HASH
        for expected_sequence, record in enumerate(records, 1):
            try:
                core = {key: record[key] for key in ("sequence", "created_at", "previous_hash", "checkpoint")}
            except (KeyError, TypeError) as exc:
                raise RuntimeGuardError(f"SUPABASE_CK_CHECKPOINT_RECORD_INVALID_SEQUENCE_{expected_sequence}") from exc
            expected_hash = hashlib.sha256(canonical_json(core).encode("utf-8")).hexdigest()
            if (record.get("sequence") != expected_sequence
                    or record.get("previous_hash") != previous
                    or record.get("entry_hash") != expected_hash):
                raise RuntimeGuardError(f"SUPABASE_CK_CHECKPOINT_CHAIN_INVALID_SEQUENCE_{expected_sequence}")
            previous = expected_hash

        if verification.get("count") != len(records) or verification.get("head") != previous:
            raise RuntimeGuardError("SUPABASE_CK_CHECKPOINT_VERIFICATION_MISMATCH")
        return {
            "valid": True,
            "count": len(records),
            "head": previous,
            "records": records[-capped:],
        }
