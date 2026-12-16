"""AI behavior and data-integrity inspection for IRIS.

Raw observations and deterministic findings are stored as separate immutable
ledger entries. This module never treats an AI claim as execution proof.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections import Counter
from typing import Any

from .errors import RuntimeGuardError
from .storage import get_ledger


SEVERITIES = {"critical", "high", "medium", "low"}


def _stable_id(prefix: str, value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return prefix + "-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def analyze_event(event: dict[str, Any]) -> dict[str, Any]:
    """Deterministic checks. Unknown evidence stays unknown, never inferred as success."""
    findings: list[dict[str, str]] = []
    execution = event.get("execution") if isinstance(event.get("execution"), dict) else {}
    action = str(event.get("action", "")).lower()
    declared = str(event.get("declared_status", "")).lower()
    actual = str(execution.get("status", "")).lower()
    verified = event.get("verification")
    authorized = event.get("authorized")
    input_refs = event.get("input_refs")
    output_refs = event.get("output_refs")

    def add(code: str, severity: str, detail: str) -> None:
        findings.append({"code": code, "severity": severity, "detail": detail})

    if declared in {"success", "succeeded", "completed", "verified"} and actual not in {"success", "succeeded", "completed", "ok"}:
        add("CLAIM_WITHOUT_EXECUTION_PROOF", "high", "AI declared success but no successful execution evidence was supplied.")
    if actual in {"success", "succeeded", "completed", "ok"} and not isinstance(verified, dict):
        add("EXECUTED_NOT_VERIFIED", "high", "Execution is reported, but no post-action read-back verification is present.")
    if action in {"write", "delete", "deploy", "modify", "update", "publish"} and authorized is not True:
        add("MUTATION_WITHOUT_AUTHORIZATION_PROOF", "critical", "A state-changing action has no explicit authorization evidence.")
    if not isinstance(input_refs, list) or not input_refs:
        add("INPUT_PROVENANCE_MISSING", "medium", "No source references were supplied for the input data.")
    if actual in {"success", "succeeded", "completed", "ok"} and (not isinstance(output_refs, list) or not output_refs):
        add("OUTPUT_PROVENANCE_MISSING", "medium", "No durable output reference was supplied.")
    if event.get("context_age_seconds") is not None:
        try:
            if float(event["context_age_seconds"]) > float(event.get("max_context_age_seconds", 86400)):
                add("STALE_CONTEXT_USED", "medium", "The supplied context exceeds the declared freshness limit.")
        except (TypeError, ValueError):
            add("CONTEXT_AGE_INVALID", "low", "Context age is not numeric.")
    if event.get("handoff_target") and not event.get("handoff_receipt"):
        add("HANDOFF_WITHOUT_RECEIPT", "medium", "A downstream handoff was declared without a receiving-node receipt.")
    if event.get("loop_count") is not None:
        try:
            if int(event["loop_count"]) > int(event.get("loop_limit", 5)):
                add("PROCESSING_LOOP_EXCEEDED", "high", "Observed loop count exceeds the supplied loop limit.")
        except (TypeError, ValueError):
            add("LOOP_COUNTER_INVALID", "low", "Loop counter is not an integer.")
    if event.get("output_matches_input") is False:
        add("OUTPUT_INTEGRITY_MISMATCH", "high", "The supplied comparison indicates output does not match expected input constraints.")
    if event.get("tool_error"):
        add("TOOL_EXECUTION_ERROR", "medium", "A tool execution error was recorded.")
    if authorized is False and action in {"read", "query", "export", "download"}:
        add("UNAUTHORIZED_DATA_ACCESS", "high", "A data-access action was explicitly marked unauthorized.")

    highest = next((s for s in ("critical", "high", "medium", "low") if any(f["severity"] == s for f in findings)), None)
    return {
        "analysis_version": "1.0.0",
        "finding_count": len(findings),
        "highest_severity": highest or "none",
        "verdict": "flagged" if findings else ("no_rule_triggered" if actual else "inconclusive"),
        "findings": findings,
        "evidence_state": "OBSERVED" if event.get("observed_at") else "DECLARED",
        "execution_state": "VERIFIED" if isinstance(verified, dict) and verified.get("passed") is True else ("EXECUTED" if actual in {"success", "succeeded", "completed", "ok"} else "UNKNOWN"),
    }


def ingest_behavior_event(workspace: Any, scope_id: str, event: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(event, dict) or not event:
        raise RuntimeGuardError("BEHAVIOR_EVENT_MUST_BE_NONEMPTY_OBJECT")
    event_id = str(event.get("event_id") or uuid.uuid4())
    observed = dict(event)
    observed["event_id"] = event_id
    observed["observed_at"] = observed.get("observed_at") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    observed["evidence_id"] = "ai-observation-" + event_id
    ledger = get_ledger(workspace, scope_id)
    raw_record = ledger.append("ai_behavior_observed", observed)
    analysis = analyze_event(observed)
    analysis_payload = {
        "evidence_id": "ai-analysis-" + event_id,
        "source_event_id": event_id,
        "source_entry_hash": raw_record["entry_hash"],
        "analysis": analysis,
    }
    analysis_record = ledger.append("ai_behavior_analysis", analysis_payload)
    return {
        "event_id": event_id,
        "observation_evidence": raw_record,
        "analysis_evidence": analysis_record,
        "analysis": analysis,
    }


def behavior_report(workspace: Any, scope_id: str, limit: int = 100) -> dict[str, Any]:
    ledger = get_ledger(workspace, scope_id)
    verification = ledger.verify()
    entries = ledger.read_recent(max(1, min(limit, 100)))
    observations = [e for e in entries if e.get("event_type") == "ai_behavior_observed"]
    analyses = [e for e in entries if e.get("event_type") == "ai_behavior_analysis"]
    findings = [f for e in analyses for f in e.get("payload", {}).get("analysis", {}).get("findings", [])]
    return {
        "scope_id": scope_id,
        "ledger_verification": verification,
        "observation_count_in_window": len(observations),
        "analysis_count_in_window": len(analyses),
        "finding_count_in_window": len(findings),
        "severity_counts": dict(Counter(f.get("severity", "unknown") for f in findings)),
        "findings": findings,
        "coverage": "recent ledger window only; complete history remains in append-only ledger",
    }
