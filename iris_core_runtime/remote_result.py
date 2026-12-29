"""Internal result storage adapter using the existing scoped Supabase Gateway.
No storage credentials or arbitrary object keys pass through this client.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
from typing import Any

from .errors import RuntimeGuardError
from .supabase_http import SupabaseHttpEvidenceLedger

INTEGRITY = "exact_event_hash_and_previous_link"


REQUEST_ASSOCIATION_INTEGRITY = "exact_request_association_and_candidate_event_hash_links"


def resolve_remote_agent_request(ledger, request_id):
    """Exact request association in owner snapshot, not recent-window inference."""
    if not isinstance(ledger, SupabaseHttpEvidenceLedger):
        raise RuntimeGuardError("REMOTE_RESULT_OWNER_UNBOUND")
    if not isinstance(request_id, str) or not request_id.strip():
        raise RuntimeGuardError("RESULT_IDENTITY_REQUIRED")
    from urllib.parse import quote
    data = ledger.client.request("POST", "/runtime-results/" + quote(ledger.scope_id, safe=""), {
        "operation": "resolve_agent_request", "kind": "agent", "request_id": request_id,
    })
    if not isinstance(data, dict):
        raise RuntimeGuardError("REMOTE_AGENT_REQUEST_ASSOCIATION_UNVERIFIED")
    run_ids, run_count = data.get("run_ids"), data.get("run_count")
    if (data.get("scope_id") != ledger.scope_id or data.get("kind") != "agent"
            or data.get("request_id") != request_id or data.get("verification") != {
                "valid": True, "integrity": REQUEST_ASSOCIATION_INTEGRITY, "full_chain_verified": False}
            or type(run_count) is not int or run_count < 0 or not isinstance(run_ids, list)
            or len(run_ids) != min(run_count, 2)
            or any(not isinstance(run, str) or not re.fullmatch(r"openai-run-[0-9a-f]{32}", run) for run in run_ids)
            or len(set(run_ids)) != len(run_ids)
            or data.get("run_ids_complete") is not (run_count == len(run_ids))):
        raise RuntimeGuardError("REMOTE_AGENT_REQUEST_ASSOCIATION_UNVERIFIED")
    return run_count, sorted(run_ids)


def _request(ledger: SupabaseHttpEvidenceLedger, operation: str, kind: str,
             identity: str, request_id: str | None = None, **fields):
    if not isinstance(ledger, SupabaseHttpEvidenceLedger):
        raise RuntimeGuardError("REMOTE_RESULT_OWNER_UNBOUND")
    if not isinstance(identity, str) or not identity.strip():
        raise RuntimeGuardError("RESULT_IDENTITY_REQUIRED")
    if kind not in ("agent", "dispatch") or (kind == "agent" and not request_id):
        raise RuntimeGuardError("RESULT_IDENTITY_REQUIRED")
    from urllib.parse import quote
    body = {"operation": operation, "kind": kind, "identity": identity, **fields}
    if request_id is not None:
        body["request_id"] = request_id
    data = ledger.client.request("POST", "/runtime-results/" + quote(ledger.scope_id, safe=""), body)
    proof = data.get("verification") if isinstance(data, dict) else None
    if (not isinstance(data, dict) or data.get("scope_id") != ledger.scope_id
            or data.get("kind") != kind or data.get("identity") != identity
            or data.get("request_id") != request_id or proof != {
                "valid": True, "integrity": INTEGRITY, "full_chain_verified": False}):
        raise RuntimeGuardError("REMOTE_RESULT_OWNER_RESPONSE_MISMATCH")
    return data


def _artifact(ledger, kind, identity):
    return {"kind": "scoped_supabase_object",
            "name": f"{ledger.scope_id}/{kind}/{hashlib.sha256(identity.encode('utf-8')).hexdigest()}"}


def read_result_events(ledger, kind, identity, request_id=None):
    data = _request(ledger, "evidence", kind, identity, request_id)
    rows = data.get("records")
    if not isinstance(rows, list) or len(rows) > 2:
        raise RuntimeGuardError("REMOTE_RESULT_OWNER_RESPONSE_MISMATCH")
    types = ({"DISPATCH_STARTED": identity, "DISPATCH_FINISHED": identity+":result"} if kind=="dispatch" else
             {"openai_agent_run_registered": identity+":registered", "openai_agent_run_completed": identity})
    seen = set()
    prior = 0
    for row in rows:
        event = row.get("event_type") if isinstance(row, dict) else None
        p = row.get("payload") if isinstance(row, dict) else None
        if (event not in types or event in seen or not isinstance(p, dict)
                or p.get("evidence_id") != types[event] or row.get("scope_id") != ledger.scope_id
                or type(row.get("id")) is not int or row["id"] <= prior
                or not isinstance(row.get("entry_hash"), str) or not re.fullmatch(r"[0-9a-f]{64}",row["entry_hash"])
                or (kind == "agent" and p.get("request_evidence_id") != request_id)):
            raise RuntimeGuardError("REMOTE_RESULT_OWNER_RESPONSE_MISMATCH")
        prior = row["id"]
        seen.add(event)
    return data["verification"], rows


def retain_remote_output(ledger, kind, identity, content: bytes, encoding: str, request_id=None):
    expected={"artifact":_artifact(ledger,kind,identity), "encoding":encoding, "bytes":len(content),
              "sha256":hashlib.sha256(content).hexdigest()}
    fields={"encoding":encoding, "content_b64":base64.b64encode(content).decode("ascii")}
    try:
        data=_request(ledger,"retain",kind,identity,request_id,**fields)
    except RuntimeGuardError as exc:
        # One retry of the identical immutable object is safe after an uncertain
        # transport/server acknowledgement, never a repeat of compute.
        if not str(exc).startswith(("SUPABASE_GATEWAY_UNAVAILABLE:", "SUPABASE_GATEWAY_HTTP_5")):
            raise
        data=_request(ledger,"retain",kind,identity,request_id,**fields)
    if data.get("status")!="RETAINED_REMOTE" or any(data.get(k)!=v for k,v in expected.items()):
        raise RuntimeGuardError("REMOTE_RESULT_RETENTION_UNRESOLVED")
    return {"status":"RETAINED_REMOTE", **expected}


def recover_remote_output(ledger, kind, identity, metadata: dict[str,Any], request_id=None):
    expected = {k: metadata.get(k) for k in ("artifact","encoding","bytes","sha256")}
    if expected["artifact"] != _artifact(ledger,kind,identity):
        raise RuntimeGuardError("REMOTE_RESULT_OUTPUT_ASSOCIATION_MISMATCH")
    data=_request(ledger,"recover",kind,identity,request_id)
    if data.get("status")!="RECOVERED_EXISTING_OUTPUT" or any(data.get(k)!=v for k,v in expected.items()):
        raise RuntimeGuardError("REMOTE_RESULT_OUTPUT_ASSOCIATION_MISMATCH")
    try:
        raw=base64.b64decode(data.get("content_b64"), validate=True)
    except (TypeError, ValueError, binascii.Error) as exc:
        raise RuntimeGuardError("REMOTE_RESULT_BYTES_INVALID") from exc
    if type(expected["bytes"]) is not int or len(raw)!=expected["bytes"] or hashlib.sha256(raw).hexdigest()!=expected["sha256"]:
        raise RuntimeGuardError("REMOTE_RESULT_BYTES_MISMATCH")
    return raw
