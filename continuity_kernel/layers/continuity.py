"""Layer 6: persist append-only checkpoints and prepare a resumable handoff."""
from dataclasses import asdict
from ..contracts import Checkpoint, WorkflowResult


class ContinuityLayer:
    def checkpoint(self, store, result: WorkflowResult):
        action = asdict(result.action_result) if result.action_result else {}
        verification = asdict(result.verification) if result.verification else {}
        evidence = []
        if result.context:
            evidence.extend(result.context.evidence)
        evidence.extend(action.get("evidence", []))
        evidence.extend(verification.get("checks", []))
        checkpoint = Checkpoint(
            work_id=result.work_item.work_id,
            stage=result.stage_history[-1] if result.stage_history else "UNKNOWN",
            status=result.status.value,
            target=result.work_item.target,
            action_result=action,
            verification=verification,
            evidence=evidence,
            unresolved=list(result.unresolved),
            next_action="Reload authoritative context and revalidate mutable state before resuming.",
        )
        if store is None:
            return {"status": "NOT_CONFIGURED", "checkpoint": asdict(checkpoint)}
        return store.save_checkpoint({**asdict(checkpoint), "scope_id": result.work_item.scope_id})

    def handoff(self, result: WorkflowResult, store=None):
        receipt = None
        if store is not None and isinstance(result.checkpoint, dict) and result.checkpoint.get("status") == "SAVED":
            candidate = {key: result.checkpoint.get(key) for key in
                         ("scope_id", "work_id", "sequence", "entry_hash")}
            try:
                observation = store.read_checkpoint(candidate)
                recorded = observation["record"]["checkpoint"]
                action = asdict(result.action_result) if result.action_result else {}
                # Normalize tuple/list differences at the JSON storage boundary.
                from ..state import canonical_json
                if (candidate["scope_id"] != result.work_item.scope_id
                        or candidate["work_id"] != result.work_item.work_id
                        or recorded.get("status") != result.status.value
                        or canonical_json(recorded.get("action_result")) != canonical_json(action)):
                    raise ValueError("CK_HANDOFF_RESULT_MISMATCH")
                receipt = observation["receipt"]
            except Exception as exc:
                result.unresolved.append(f"Handoff readback unavailable: {type(exc).__name__}")
        return {
            "scope_id": result.work_item.scope_id,
            "receipt": receipt,
            "readback_status": "OWNER_RECORD_MATCHED" if receipt else "UNAVAILABLE",
            "work_id": result.work_item.work_id,
            "status": result.status.value,
            "last_stage": result.stage_history[-1] if result.stage_history else None,
            "unresolved": list(result.unresolved),
            "next_action": "On the next turn, reload authoritative state before taking another action.",
            "background_execution": False,
        }
