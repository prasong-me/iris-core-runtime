"""Layer 4: execute only the selected capability after authorization checks."""
from ..contracts import ActionResult, ToolDescriptor, WorkItem


class ActionLayer:
    def execute(self, executor, tool: ToolDescriptor, work_item: WorkItem) -> ActionResult:
        if tool.mutating and work_item.authorized is not True:
            return ActionResult(
                status="BLOCKED_PERMISSION", tool_name=tool.name,
                target=work_item.target, operation=work_item.operation,
                error="Explicit authorization is required",
            )
        result = executor.execute(tool, work_item)
        if not isinstance(result, ActionResult):
            raise TypeError("ToolExecutor.execute must return ActionResult")
        result.tool_name = result.tool_name or tool.name
        result.target = result.target or work_item.target
        result.operation = result.operation or work_item.operation
        return result

    def blocked(self, reason: str, tool, work_item: WorkItem) -> ActionResult:
        status = "BLOCKED_PERMISSION" if "authorization" in reason.lower() or "permission" in reason.lower() else "BLOCKED_TOOL_UNAVAILABLE"
        return ActionResult(status=status, tool_name=tool.name if tool else None,
                            target=work_item.target, operation=work_item.operation, error=reason)
