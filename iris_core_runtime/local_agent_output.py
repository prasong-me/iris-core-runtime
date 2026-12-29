"""Local-file owner result recovery. No compute, new ledger, or network route."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from .evidence import EvidenceLedger
from .errors import RuntimeGuardError
from .security import jailed_path, retain_exact_file, exclusive_lock

def _path(workspace: Path, run_id: str) -> Path:
    if not isinstance(run_id, str) or not re.fullmatch(r"openai-run-[0-9a-f]{32}", run_id):
        raise RuntimeGuardError("INVALID_LOCAL_RESULT_RUN_ID")
    expected = workspace.resolve() / "agent-results" / f"{run_id}.txt"
    target = jailed_path(workspace, expected)
    if target != expected:
        raise RuntimeGuardError("LOCAL_RESULT_PATH_IDENTITY_MISMATCH")
    return target

def _same_owner(workspace: Path, ledger: EvidenceLedger) -> None:
    if not isinstance(ledger, EvidenceLedger) or ledger.root != workspace.resolve():
        raise RuntimeGuardError("LOCAL_FILE_OWNER_REQUIRED")

def retain_local_output(workspace: Path, ledger: EvidenceLedger,
                        run_id: str, output_text: str) -> dict[str, str]:
    """Save bytes before the completion evidence is appended. Never overwrite."""
    _same_owner(workspace, ledger)
    target = _path(workspace, run_id)
    retain_exact_file(workspace, target, output_text.encode("utf-8"))
    return {"kind": "scoped_local_file", "name": target.relative_to(workspace.resolve()).as_posix()}

def recover_local_output(workspace: Path, ledger: EvidenceLedger, request_id: str,
                         run_id: str | None = None) -> dict[str, Any]:
    """Recover privately from a verified owner snapshot; never start a new run."""
    _same_owner(workspace, ledger)
    if run_id is not None:
        _path(workspace, run_id)
    # This owner already verifies the complete existing file under its lock.
    # Use the same verification, not the bounded ordinary presentation window.
    with exclusive_lock(ledger.lock):
        entries, _, _ = ledger._read_verify()
    matches = [
        e["payload"] for e in entries
        if e.get("event_type") == "openai_agent_run_completed"
        and (e.get("payload") or {}).get("request_evidence_id") == request_id
        and (run_id is None or (e.get("payload") or {}).get("evidence_id") == run_id)
    ]
    if len(matches) != 1:
        return {"status": "AMBIGUOUS_REQUEST" if matches else "NOT_RECORDED"}
    p = matches[0]
    if p.get("status") != "model_completed":
        return {"status": "COMPLETION_NOT_RECORDED"}
    target = _path(workspace, p["evidence_id"])
    expected_ref = {"kind": "scoped_local_file", "name": target.relative_to(workspace.resolve()).as_posix()}
    if p.get("output_artifact") != expected_ref:
        return {"status": "RESULT_NOT_RETAINED"}
    try:
        data = target.read_bytes()
    except FileNotFoundError:
        return {"status": "RESULT_BYTES_UNAVAILABLE"}
    if hashlib.sha256(data).hexdigest() != p.get("output_sha256"):
        raise RuntimeGuardError("LOCAL_RESULT_BYTES_MISMATCH")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeGuardError("LOCAL_RESULT_BYTES_MISMATCH") from exc
    if type(p.get("output_chars")) is not int or len(text) != p["output_chars"]:
        raise RuntimeGuardError("LOCAL_RESULT_LENGTH_MISMATCH")
    return {"status": "RECOVERED_EXISTING_RESULT", "final_output": text,
            "task_execution_status": "UNKNOWN",
            "owner_evidence_read_back": True}
