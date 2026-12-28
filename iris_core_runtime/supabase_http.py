from __future__ import annotations

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from typing import Any

from .errors import DuplicateEvidenceError, RuntimeGuardError

ACTIONS_GATEWAY_URL = "https://jxpqkaevlqhddovpvjib.supabase.co/functions/v1/iris-runtime-gateway"


class SupabaseHttpClient:
    def __init__(self, base_url: str | None = None, token: str | None = None):
        self.base_url = (base_url or os.getenv("IRIS_SUPABASE_GATEWAY_URL", "")).strip().rstrip("/")
        self.token = (token or os.getenv("IRIS_SUPABASE_GATEWAY_TOKEN", "")).strip()
        self.actions_oidc = os.getenv("IRIS_GITHUB_ACTIONS_OIDC_TOKEN", "").strip()
        if self.actions_oidc and (self.token or self.base_url != ACTIONS_GATEWAY_URL):
            raise RuntimeGuardError("SUPABASE_ACTIONS_GATEWAY_IDENTITY_MISMATCH")
        if not self.base_url or not (self.token or self.actions_oidc):
            raise RuntimeGuardError("SUPABASE_HTTP_GATEWAY_CONFIG_REQUIRED")

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            self.base_url + path,
            data=body,
            method=method,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                **({"x-iris-actions-oidc": self.actions_oidc} if self.actions_oidc
                   else {"x-iris-runtime-token": self.token}),
            },
        )
        try:
            with urlopen(request, timeout=20) as response:
                raw = response.read()
                return json.loads(raw.decode("utf-8")) if raw else {}
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:800]
            raise RuntimeGuardError(f"SUPABASE_GATEWAY_HTTP_{exc.code}:{detail}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise RuntimeGuardError(f"SUPABASE_GATEWAY_UNAVAILABLE:{exc}") from exc


class SupabaseHttpEvidenceLedger:
    backend = "supabase_http"

    def __init__(self, scope_id: str, client: SupabaseHttpClient | None = None):
        self.scope_id = scope_id
        self.client = client or SupabaseHttpClient()
        self.path = "/ledger/" + quote(scope_id, safe="")

    def append(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise TypeError("payload must be a dict")
        if not isinstance(payload.get("evidence_id"), str) or not payload["evidence_id"].strip():
            raise RuntimeGuardError("EVIDENCE_ID_REQUIRED")
        result = self.client.request("POST", self.path, {"event_type": event_type, "payload": payload})
        if result.get("duplicate"):
            raise DuplicateEvidenceError("DUPLICATE_EVIDENCE_ID:" + str(result.get("evidence_id")))
        return result

    def read_snapshot(self, limit: int = 20) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        capped = max(1, min(int(limit), 100))
        result = self.client.request("GET", self.path + "?" + urlencode({"limit": capped}))
        verification, entries = result.get("verification"), result.get("entries")
        if (result.get("scope_id") != self.scope_id
                or not isinstance(verification, dict) or verification.get("valid") is not True
                or type(verification.get("entries")) is not int or verification["entries"] < 0
                or not isinstance(verification.get("head"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", verification["head"])
                or not isinstance(entries, list)
                or len(entries) != min(verification["entries"], capped)):
            raise RuntimeGuardError("SUPABASE_LEDGER_VERIFICATION_MISMATCH")
        if any(not isinstance(row, dict) or row.get("scope_id") != self.scope_id
               or not isinstance(row.get("entry_hash"), str)
               or not re.fullmatch(r"[0-9a-f]{64}", row["entry_hash"]) for row in entries):
            raise RuntimeGuardError("SUPABASE_LEDGER_SCOPE_OR_HASH_MISMATCH")
        if (entries and entries[-1]["entry_hash"] != verification["head"]
                or not entries and verification["head"] != "0" * 64):
            raise RuntimeGuardError("SUPABASE_LEDGER_HEAD_MISMATCH")
        for before, after in zip(entries, entries[1:]):
            if after.get("prev_hash") != before["entry_hash"]:
                raise RuntimeGuardError("SUPABASE_LEDGER_WINDOW_CHAIN_MISMATCH")
        return verification, entries

    def verify(self) -> dict[str, Any]:
        return self.read_snapshot(1)[0]

    def read_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.read_snapshot(limit)[1]


class SupabaseHttpSummaryStore:
    backend = "supabase_http"

    def __init__(self, client: SupabaseHttpClient | None = None):
        self.client = client or SupabaseHttpClient()

    def save_summary(self, scope_id: str, window_id: str, summary_text: str, artifact_refs: list[str]) -> dict[str, Any]:
        result = self.client.request(
            "POST", "/summary/" + quote(scope_id, safe=""),
            {"window_id": window_id, "summary_text": summary_text, "artifact_refs": artifact_refs},
        )
        return result

    def list_summaries(self, scope_id: str, limit: int = 20) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 100))
        result = self.client.request(
            "GET", "/summary/" + quote(scope_id, safe="") + "?" + urlencode({"limit": capped}),
        )
        items = result.get("summaries")
        if not isinstance(items, list):
            raise RuntimeGuardError("SUPABASE_SUMMARY_READ_FAILED")
        return items
