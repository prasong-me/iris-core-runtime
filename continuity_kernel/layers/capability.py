"""Layer 3: discover and select a compatible registered capability."""
from ..contracts import ContextSnapshot, ToolDescriptor, WorkItem


class CapabilityLayer:
    def discover(self, registry, work_item: WorkItem, context: ContextSnapshot):
        tools = tuple(registry.discover(work_item, context))
        if any(not isinstance(tool, ToolDescriptor) for tool in tools):
            raise TypeError("ToolRegistry must return ToolDescriptor entries")
        return tools

    def select(self, tools, work_item: WorkItem, context: ContextSnapshot):
        candidates = [
            tool for tool in tools
            if work_item.operation in tool.operations
            and tool.name == work_item.requested_tool
        ]
        target_type = work_item.target.split(":", 1)[0]
        candidates = [tool for tool in candidates if not tool.target_types or target_type in tool.target_types]
        if not candidates:
            return None, "No discovered tool matches the requested tool, operation, and target"
        if len(candidates) != 1:
            return None, "Tool selection is ambiguous"
        selected = candidates[0]
        if selected.mutating and not work_item.authorized:
            return selected, "Explicit user authorization is required for this mutating operation"
        if selected.required_permission not in context.permissions:
            return selected, f"Required permission is unavailable: {selected.required_permission}"
        return selected, None
