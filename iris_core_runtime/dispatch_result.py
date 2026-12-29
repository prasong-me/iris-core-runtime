"""Use the existing scoped dispatch ledger and file owner, not a new route."""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
from typing import Any
from .evidence import EvidenceLedger
from .errors import RuntimeGuardError
from .security import exclusive_lock, jailed_path, retain_exact_file
from .supabase_http import SupabaseHttpEvidenceLedger
from .remote_result import read_result_events, retain_remote_output, recover_remote_output

def _validate_id(evidence_id):
    if not isinstance(evidence_id, str) or not evidence_id.strip():
        raise RuntimeGuardError("EVIDENCE_ID_REQUIRED")

def _path(workspace, evidence_id):
    _validate_id(evidence_id)
    name = hashlib.sha256(evidence_id.encode("utf-8")).hexdigest()
    return jailed_path(workspace, f"dispatch-results/{name}.result")

def _is_json(value):
    if value is None or type(value) in (str, bool, int):
        return True
    if type(value) is float:
        return math.isfinite(value)
    if type(value) is list:
        return all(_is_json(x) for x in value)
    if type(value) is dict:
        return all(type(k) is str and _is_json(v) for k, v in value.items())
    return False

def _encode(output):
    if isinstance(output, str):
        return "utf8-text", output.encode("utf-8")
    if not _is_json(output):
        raise TypeError("NON_JSON_ROUTE_OUTPUT")
    return "json-value", json.dumps(output, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")

def retain_dispatch_output(workspace: Path, ledger: Any, evidence_id: str, output: Any):
    is_remote = isinstance(ledger, SupabaseHttpEvidenceLedger)
    if not is_remote and (not isinstance(ledger, EvidenceLedger) or ledger.root != workspace.resolve()):
        return {"status": "REMOTE_RESULT_OWNER_UNBOUND"}
    try:
        encoding, content = _encode(output)
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
        return {"status": "OUTPUT_REPRESENTATION_UNSUPPORTED"}
    if is_remote:
        try:
            return retain_remote_output(ledger, "dispatch", evidence_id, content, encoding)
        except (RuntimeGuardError, OSError, ValueError, UnicodeError):
            return {"status": "REMOTE_RESULT_RETENTION_UNRESOLVED"}
    try:
        target = _path(workspace, evidence_id)
        retain_exact_file(workspace, target, content)
    except (OSError, RuntimeGuardError, UnicodeError):
        return {"status": "OUTPUT_RETENTION_UNRESOLVED"}
    return {
        "status": "RETAINED_LOCAL",
        "artifact": {"kind": "scoped_local_file", "name": target.relative_to(workspace.resolve()).as_posix()},
        "encoding": encoding, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
    }

def recover_dispatch_result(workspace: Path, ledger: Any, evidence_id: str):
    _validate_id(evidence_id)
    is_local = isinstance(ledger, EvidenceLedger)
    if is_local:
        if ledger.root != workspace.resolve():
            raise RuntimeGuardError("LOCAL_FILE_OWNER_REQUIRED")
        # The existing local owner verifies its full chain under the original lock.
        with exclusive_lock(ledger.lock):
            entries, _, _ = ledger._read_verify()
        complete = True
    elif isinstance(ledger, SupabaseHttpEvidenceLedger):
        _, entries = read_result_events(ledger,"dispatch",evidence_id)
        complete = True  # Exact identifier pair, not the full ledger.
    else:
        verification, entries = ledger.read_snapshot(100)
        if verification.get("valid") is not True or type(verification.get("entries")) is not int:
            raise RuntimeGuardError("DISPATCH_OWNER_UNVERIFIED")
        complete = verification["entries"] == len(entries)
    lookup = {r.get("payload", {}).get("evidence_id"): r for r in entries}
    start = lookup.get(evidence_id)
    finish = lookup.get(evidence_id + ":result")
    if start and start.get("event_type") != "DISPATCH_STARTED":
        return {"status": "EVIDENCE_ID_CONFLICT"}
    if not finish:
        if start:
            return {"status": "STARTED_RESULT_UNRESOLVED"}
        return {"status": "NOT_RECORDED" if complete else "OWNER_WINDOW_INCOMPLETE"}
    p = finish.get("payload", {})
    if (finish.get("event_type") != "DISPATCH_FINISHED"
            or p.get("correlation_id") != evidence_id or (complete and not start)
            or (p.get("success"), p.get("status")) not in ((True,"succeeded"), (False,"recovery_pending"))):
        return {"status": "EVIDENCE_ID_CONFLICT"}
    # Result metadata is already recorded; no operation is invoked.
    answer = {"status": "RECORDED_DISPATCH_RESULT", "result": p,
              "owner_evidence_read_back": True, "effect_authorized": False}
    retain = p.get("output_retention", {})
    if p["success"] is not True:
        return answer
    if retain.get("status") == "RETAINED_REMOTE":
        if not isinstance(ledger, SupabaseHttpEvidenceLedger):
            return {**answer,"output_status":"REMOTE_RESULT_OWNER_UNBOUND"}
        data = recover_remote_output(ledger,"dispatch",evidence_id,retain)
        text = data.decode("utf-8")
        if retain.get("encoding") == "utf8-text":
            output = text
        elif retain.get("encoding") == "json-value":
            output = json.loads(text)
        else:
            raise RuntimeGuardError("DISPATCH_OUTPUT_ENCODING_UNKNOWN")
        return {**answer,"output_status":"RECOVERED_EXISTING_OUTPUT","output":output,
                "full_chain_verified":False}
    if retain.get("status") != "RETAINED_LOCAL":
        return answer
    if not is_local:
        return {**answer, "output_status": "LOCAL_RESULT_OWNER_REQUIRED"}
    target = _path(workspace, evidence_id)
    expected = {"kind":"scoped_local_file","name":target.relative_to(workspace.resolve()).as_posix()}
    if retain.get("artifact") != expected:
        raise RuntimeGuardError("DISPATCH_OUTPUT_ASSOCIATION_MISMATCH")
    try:
        data = target.read_bytes()
    except FileNotFoundError:
        return {**answer, "output_status":"RESULT_BYTES_UNAVAILABLE"}
    if len(data) != retain.get("bytes") or hashlib.sha256(data).hexdigest() != retain.get("sha256"):
        raise RuntimeGuardError("DISPATCH_OUTPUT_BYTES_MISMATCH")
    text = data.decode("utf-8")
    if retain.get("encoding") == "utf8-text":
        output = text
    elif retain.get("encoding") == "json-value":
        output = json.loads(text)
    else:
        raise RuntimeGuardError("DISPATCH_OUTPUT_ENCODING_UNKNOWN")
    return {**answer, "output_status":"RECOVERED_EXISTING_OUTPUT", "output":output}
