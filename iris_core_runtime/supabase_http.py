from __future__ import annotations

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from typing import Any

from .errors import DuplicateEvidenceError, RuntimeGuardError

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def urlopen(request, timeout):
    return build_opener(_NoRedirect()).open(request, timeout=timeout)


class SupabaseHttpClient:
    def __init__(self, base_url: str | None = None, token: str | None = None):
        self.base_url = (base_url or os.getenv("IRIS_SUPABASE_GATEWAY_URL", "")).strip().rstrip("/")
        self.token = (token or os.getenv("IRIS_SUPABASE_GATEWAY_TOKEN", "")).strip()
        if not self.base_url or not self.token:
            raise RuntimeGuardError("SUPABASE_HTTP_GATEWAY_CONFIG_REQUIRED:" + json.dumps({"url_configured":bool(self.base_url),"token_configured":bool(self.token),"backend":"supabase_http"}))
        parsed=urlsplit(self.base_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise RuntimeGuardError("SUPABASE_HTTP_GATEWAY_URL_INVALID")

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            self.base_url + path,
            data=body,
            method=method,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "x-iris-runtime-token": self.token,
            },
        )
        try:
            with urlopen(request, timeout=20) as response:
                raw = response.read()
                return json.loads(raw.decode("utf-8")) if raw else {}
        except HTTPError as exc:
            raise RuntimeGuardError(f"SUPABASE_GATEWAY_HTTP_{exc.code}") from None
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            raise RuntimeGuardError(f"SUPABASE_GATEWAY_UNAVAILABLE:{type(exc).__name__}") from None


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

    def verify(self) -> dict[str, Any]:
        result = self.client.request("GET", self.path + "?" + urlencode({"limit": 1}))
        verification = result.get("verification")
        if not isinstance(verification, dict) or verification.get("valid") is not True:
            raise RuntimeGuardError("SUPABASE_LEDGER_VERIFICATION_FAILED")
        return verification

    def read_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 100))
        result = self.client.request("GET", self.path + "?" + urlencode({"limit": capped}))
        entries = result.get("entries")
        if not isinstance(entries, list):
            raise RuntimeGuardError("SUPABASE_LEDGER_READ_FAILED")
        return entries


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
