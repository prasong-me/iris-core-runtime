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
        return store.save_checkpoint(checkpoint)

    def handoff(self, result: WorkflowResult):
        return {
            "work_id": result.work_item.work_id,
            "status": result.status.value,
            "last_stage": result.stage_history[-1] if result.stage_history else None,
            "unresolved": list(result.unresolved),
            "next_action": "On the next turn, reload authoritative state before taking another action.",
            "background_execution": False,
        }
