"""Direct Agent attempt association in the original scoped evidence owner."""
from __future__ import annotations
import re
from typing import Any
from .errors import RuntimeGuardError
from .evidence import EvidenceLedger
from .security import exclusive_lock
from .local_agent_output import recover_local_output
from .supabase_http import SupabaseHttpEvidenceLedger
from .remote_result import read_result_events, recover_remote_output, resolve_remote_agent_request

RUN = re.compile(r"openai-run-[0-9a-f]{32}\Z")
TRACE = re.compile(r"iris-trace-[0-9a-f]{32}\Z")

def _valid_run(value):
    return isinstance(value,str) and RUN.fullmatch(value) is not None

def _valid_request(value):
    return isinstance(value,str) and bool(value.strip())

def register_agent_attempt(ledger: Any, request_id: str, run_id: str, trace_id: str, model: str):
    if (not _valid_request(request_id) or not _valid_run(run_id)
            or not isinstance(trace_id,str) or not TRACE.fullmatch(trace_id)
            or not isinstance(model,str) or not model.strip()):
        raise RuntimeGuardError("AGENT_ATTEMPT_IDENTITY_INVALID")
    # This event is an association; it does not say a provider request was sent.
    payload = {
        "evidence_id":run_id+":registered", "run_evidence_id":run_id,
        "request_evidence_id":request_id, "trace_id":trace_id,
        "model":model, "status":"attempt_registered",
    }
    ledger.append("openai_agent_run_registered", payload)
    require_exact_agent_event(ledger, "openai_agent_run_registered", payload)
    return payload

def _owner_snapshot(ledger: Any):
    if isinstance(ledger, EvidenceLedger):
        with exclusive_lock(ledger.lock):
            rows, head, _ = ledger._read_verify()
        verified = {"valid": True, "entries": len(rows), "head": head}
    else:
        verified, rows = ledger.read_snapshot(100)
    if (not isinstance(verified, dict) or verified.get("valid") is not True
            or type(verified.get("entries")) is not int or not isinstance(rows, list)
            or verified["entries"] < len(rows)):
        raise RuntimeGuardError("AGENT_ATTEMPT_OWNER_UNVERIFIED")
    return verified, rows, verified["entries"] == len(rows)


def require_exact_agent_event(ledger: Any, event_type: str, payload: dict) -> dict:
    """Read exact owner association; missing acknowledgement cannot launch compute."""
    if isinstance(ledger, SupabaseHttpEvidenceLedger):
        run_id = payload.get("run_evidence_id") if event_type == "openai_agent_run_registered" else payload.get("evidence_id")
        verified, rows = read_result_events(ledger, "agent", run_id, payload.get("request_evidence_id"))
    else:
        verified, rows, _ = _owner_snapshot(ledger)
    matching = [row for row in rows if isinstance(row, dict)
                and isinstance(row.get("payload"), dict)
                and row["payload"].get("evidence_id") == payload["evidence_id"]]
    if (len(matching) != 1 or matching[0].get("event_type") != event_type
            or matching[0]["payload"] != payload):
        marker = "AGENT_ATTEMPT_REGISTRATION_READBACK_FAILED" if event_type == "openai_agent_run_registered" else "OPENAI_RUN_EVIDENCE_READBACK_FAILED"
        raise RuntimeGuardError(marker)
    return verified


def resolve_agent_attempt(ledger: Any, request_id: str, run_id: str | None=None):
    """Existing authorized owner only. Metadata resolution, no compute, no writes."""
    if not _valid_request(request_id) or (run_id is not None and not _valid_run(run_id)):
        raise RuntimeGuardError("AGENT_ATTEMPT_IDENTITY_INVALID")
    if isinstance(ledger, SupabaseHttpEvidenceLedger):
        if run_id is None:
            count, identities = resolve_remote_agent_request(ledger, request_id)
            if count == 0:
                return {"status":"ATTEMPT_NOT_RECORDED","effect_authorized":False,
                        "association_scope":"EXACT_REQUEST_METADATA"}
            if count > 1:
                return {"status":"AMBIGUOUS_REQUEST","run_ids":identities,"run_count":count,
                        "run_ids_complete":count == len(identities),"effect_authorized":False}
            run_id = identities[0]
            _, rows = read_result_events(ledger,"agent",run_id,request_id)
            if not rows:
                raise RuntimeGuardError("AGENT_REQUEST_ASSOCIATION_READBACK_FAILED")
        else:
            _, rows = read_result_events(ledger,"agent",run_id,request_id)
        # Exact pair lookup covers these two identifiers, not the full chain
        # or an unbounded request-wide search for other attempts.
        complete = True
    else:
        _, rows, complete = _owner_snapshot(ledger)
    by_id={}
    request_runs=set()
    for i,row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("payload"), dict):
            raise RuntimeGuardError("AGENT_ATTEMPT_OWNER_UNVERIFIED")
        p=row["payload"]
        event=row.get("event_type")
        if event=="openai_agent_run_registered":
            identity=p.get("run_evidence_id")
            if not _valid_run(identity) or p.get("evidence_id")!=identity+":registered":
                if p.get("request_evidence_id")==request_id:
                    return {"status":"ATTEMPT_ASSOCIATION_CONFLICT"}
                continue
            kind="registered"
        elif event=="openai_agent_run_completed":
            identity=p.get("evidence_id")
            if not _valid_run(identity):
                if p.get("request_evidence_id")==request_id:
                    return {"status":"ATTEMPT_ASSOCIATION_CONFLICT"}
                continue
            kind="complete"
        else:
            continue
        attempt=by_id.setdefault(identity,{})
        if kind in attempt:
            return {"status":"ATTEMPT_ASSOCIATION_CONFLICT"}
        attempt[kind]=(i,p)
        if p.get("request_evidence_id")==request_id:
            request_runs.add(identity)
    if run_id is None:
        if not complete:
            return {"status":"REQUEST_WINDOW_INCOMPLETE"}
        if len(request_runs)>1:
            return {"status":"AMBIGUOUS_REQUEST","run_ids":sorted(request_runs)}
        if not request_runs:
            return {"status":"ATTEMPT_NOT_RECORDED"}
        run_id=next(iter(request_runs))
    attempt=by_id.get(run_id,{})
    if not attempt:
        return {"status":"ATTEMPT_NOT_RECORDED" if complete else "OWNER_WINDOW_INCOMPLETE"}
    for _,p in attempt.values():
        if p.get("request_evidence_id")!=request_id:
            return {"status":"ATTEMPT_ASSOCIATION_CONFLICT"}
    registered=attempt.get("registered")
    completed=attempt.get("complete")
    if registered and registered[1].get("status")!="attempt_registered":
        return {"status":"ATTEMPT_ASSOCIATION_CONFLICT"}
    if not completed:
        return {"status":"REGISTERED_OUTCOME_UNRESOLVED","run_id":run_id,
                "effect_authorized":False}
    cp=completed[1]
    if cp.get("status")!="model_completed":
        return {"status":"ATTEMPT_ASSOCIATION_CONFLICT"}
    if registered:
        if (registered[0]>=completed[0] or registered[1].get("trace_id")!=cp.get("trace_id")
                or registered[1].get("model")!=cp.get("model")):
            return {"status":"ATTEMPT_ASSOCIATION_CONFLICT"}
        status="REGISTERED_COMPLETION_RECORDED"
    else:
        status="LEGACY_COMPLETION_RECORDED" if complete else "COMPLETION_ASSOCIATION_PARTIAL"
    return {"status":status,"run_id":run_id,"completion":cp,"effect_authorized":False}

def recover_agent_attempt_output(workspace, ledger, request_id, run_id=None):
    """Private owner consumer; no provider execution or new public API route."""
    resolved=resolve_agent_attempt(ledger,request_id,run_id)
    if resolved["status"] not in ("REGISTERED_COMPLETION_RECORDED","LEGACY_COMPLETION_RECORDED"):
        return resolved
    if isinstance(ledger,SupabaseHttpEvidenceLedger):
        completion=resolved["completion"]
        if completion.get("output_retention_status")!="RETAINED_REMOTE":
            return {**resolved,"output_status":completion.get("output_retention_status","REMOTE_RESULT_OWNER_UNBOUND")}
        metadata={"artifact":completion.get("output_artifact"),"encoding":"utf8-text",
                  "bytes":completion.get("output_bytes"),"sha256":completion.get("output_sha256")}
        raw=recover_remote_output(ledger,"agent",resolved["run_id"],metadata,request_id)
        try:
            output=raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RuntimeGuardError("REMOTE_RESULT_BYTES_INVALID") from exc
        if type(completion.get("output_chars")) is not int or len(output)!=completion["output_chars"]:
            raise RuntimeGuardError("REMOTE_RESULT_LENGTH_MISMATCH")
        return {**resolved,"private_result":{"status":"RECOVERED_EXISTING_RESULT","final_output":output,
                    "task_execution_status":"UNKNOWN","owner_evidence_read_back":True,
                    "full_chain_verified":False}}
    if not isinstance(ledger,EvidenceLedger):
        return {**resolved,"output_status":"REMOTE_RESULT_OWNER_UNBOUND"}
    return {**resolved,"private_result":recover_local_output(workspace,ledger,request_id,resolved["run_id"])}
