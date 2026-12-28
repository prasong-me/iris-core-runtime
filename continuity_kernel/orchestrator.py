"""Turn-driven seven-layer Continuity Kernel orchestrator."""
from .contracts import Stage, Status, WorkflowResult
from .layers import (
    ActionLayer, AssuranceLayer, CapabilityLayer, ContextLayer,
    ContinuityLayer, DeliveryLayer, DirectionLayer, EvidenceGovernance,
)


class ContinuityKernel:
    def __init__(self, *, context_provider, tool_registry, executor, verifier,
                 state_store=None, delivery_port=None):
        self.context_provider = context_provider
        self.tool_registry = tool_registry
        self.executor = executor
        self.verifier = verifier
        self.state_store = state_store
        self.delivery_port = delivery_port
        self.direction = DirectionLayer()
        self.context = ContextLayer()
        self.capability = CapabilityLayer()
        self.action = ActionLayer()
        self.assurance = AssuranceLayer()
        self.governance = EvidenceGovernance()
        self.continuity = ContinuityLayer()
        self.delivery = DeliveryLayer()

    def run(self, instruction: str, **options) -> WorkflowResult:
        item = self.direction.receive(instruction, **options)
        result = WorkflowResult(work_item=item, status=Status.RUNNING)
        result.stage_history.append(Stage.RECEIVE.value)
        try:
            result.context = self.context.inspect(self.context_provider, item)
            result.stage_history.append(Stage.CONTEXT.value)
            tools = self.capability.discover(self.tool_registry, item, result.context)
            result.stage_history.append(Stage.DISCOVER.value)
            selected, block_reason = self.capability.select(tools, item, result.context)
            result.selected_tool = selected
            result.stage_history.append(Stage.SELECT.value)
            if block_reason:
                result.action_result = self.action.blocked(block_reason, selected, item)
                result.status = (
                    Status.BLOCKED_PERMISSION
                    if "permission" in block_reason.lower() or "authorization" in block_reason.lower()
                    else Status.BLOCKED_TOOL_UNAVAILABLE
                )
                result.unresolved.append(block_reason)
            else:
                result.action_result = self.action.execute(self.executor, selected, item)
            result.stage_history.extend((Stage.EXECUTE.value, Stage.CAPTURE.value))
            if result.action_result.status.upper() in {"SUCCESS", "COMPLETED", "OK"}:
                result.verification = self.assurance.verify(self.verifier, item, result.action_result, result.context)
                result.stage_history.append(Stage.VERIFY.value)
                evidence = list(result.context.evidence) + list(result.action_result.evidence) + list(result.verification.checks)
                final_status, issues = self.governance.completion_status(result.action_result, result.verification, evidence)
                result.status = Status.COMPLETED_VERIFIED if final_status == "COMPLETED_VERIFIED" else Status.EXECUTED_UNVERIFIED
                result.unresolved.extend(issues)
                result.unresolved.extend(result.verification.limitations)
            else:
                result.stage_history.append(Stage.VERIFY.value)
                action_status = result.action_result.status.upper()
                result.status = Status.BLOCKED_PERMISSION if action_status == "BLOCKED_PERMISSION" else (
                    Status.BLOCKED_TOOL_UNAVAILABLE if action_status == "BLOCKED_TOOL_UNAVAILABLE" else Status.FAILED
                )
                result.unresolved.append(result.action_result.error or "Action did not complete")
            result.unresolved.extend(result.context.unknowns)
            result.stage_history.append(Stage.RECORD.value)
            result.checkpoint = self.continuity.checkpoint(self.state_store, result)
            result.delivery = self.delivery.deliver(self.delivery_port, result)
            result.stage_history.append(Stage.DELIVER.value)
            result.feedback_classification = self.direction.classify_feedback(options.get("feedback"))
            result.stage_history.extend((Stage.FEEDBACK.value, Stage.CONTINUITY.value))
            result.handoff = self.continuity.handoff(result, self.state_store)
            return result
        except Exception as exc:
            result.status = Status.FAILED
            result.unresolved.append(f"{type(exc).__name__}: {exc}")
            if Stage.RECORD.value not in result.stage_history:
                result.stage_history.append(Stage.RECORD.value)
                try:
                    result.checkpoint = self.continuity.checkpoint(self.state_store, result)
                except Exception as checkpoint_error:
                    result.unresolved.append(f"Checkpoint persistence failed: {type(checkpoint_error).__name__}: {checkpoint_error}")
            result.handoff = self.continuity.handoff(result, self.state_store)
            raise
