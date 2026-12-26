"""Layer 1: instruction intake and work-item normalization."""
from uuid import uuid4
from ..contracts import WorkItem


class DirectionLayer:
    def receive(self, instruction: str, *, tool_name: str, arguments: dict,
                authorized: bool = False, scope_id: str = "default",
                work_id: str | None = None) -> WorkItem:
        if not isinstance(instruction, str) or not instruction.strip():
            raise ValueError("instruction must be a non-empty string")
        if not isinstance(tool_name, str) or not tool_name.strip():
            raise ValueError("tool_name must be a non-empty string")
        if not isinstance(arguments, dict):
            raise TypeError("arguments must be an object")
        if not isinstance(authorized, bool):
            raise TypeError("authorized must be an explicit boolean")
        if not isinstance(scope_id, str) or not scope_id.strip():
            raise ValueError("scope_id must be a non-empty string")
        return WorkItem(
            work_id or f"CK-{uuid4().hex[:12]}",
            instruction.strip(),
            f"iris-tool:{tool_name}",
            "call",
            tool_name,
            dict(arguments),
            authorized,
            scope_id,
        )

    def classify_feedback(self, feedback: str | None) -> str:
        if not feedback:
            return "NO_NEW_FEEDBACK"
        value = feedback.casefold()
        if any(word in value for word in ("ผิด", "แก้", "ไม่ถูก", "missing", "wrong", "repair")):
            return "CORRECTION"
        if any(word in value for word in ("อนุมัติ", "approved", "ยืนยันให้ทำ")):
            return "APPROVAL_OR_AUTHORIZATION"
        return "NEW_CONSTRAINT_OR_INSTRUCTION"
