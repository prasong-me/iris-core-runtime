"""Layer 2: reconstruct authoritative runtime context and permissions."""
from ..contracts import ContextSnapshot, WorkItem


class ContextLayer:
    def inspect(self, provider, work_item: WorkItem) -> ContextSnapshot:
        snapshot = provider.inspect(work_item)
        if not isinstance(snapshot, ContextSnapshot):
            raise TypeError("ContextProvider.inspect must return ContextSnapshot")
        if not snapshot.source:
            snapshot.unknowns = tuple(snapshot.unknowns) + ("Context source is unidentified",)
        return snapshot
