"""Typed contracts for the integrated seven-layer Continuity Kernel."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Mapping, Sequence


class Stage(str, Enum):
    RECEIVE = "01_receive_instruction"
    CONTEXT = "02_context_state"
    DISCOVER = "03_tool_discovery"
    SELECT = "04_tool_selection"
    EXECUTE = "05_tool_execution"
    CAPTURE = "06_result_capture"
    VERIFY = "07_independent_verification"
    RECORD = "08_state_checkpoint"
    DELIVER = "09_delivery"
    FEEDBACK = "10_feedback"
    CONTINUITY = "11_handoff"


class Status(str, Enum):
    RUNNING = "RUNNING"
    COMPLETED_VERIFIED = "COMPLETED_VERIFIED"
    EXECUTED_UNVERIFIED = "EXECUTED_UNVERIFIED"
    BLOCKED_TOOL_UNAVAILABLE = "BLOCKED_TOOL_UNAVAILABLE"
    BLOCKED_PERMISSION = "BLOCKED_PERMISSION"
    BLOCKED_INPUT = "BLOCKED_INPUT"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class WorkItem:
    work_id: str
    instruction: str
    target: str
    operation: str
    requested_tool: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    authorized: bool = False
    scope_id: str = "default"
    constraints: tuple[str, ...] = ()


@dataclass
class ContextSnapshot:
    source: str
    state: Mapping[str, Any] = field(default_factory=dict)
    dependencies: Sequence[str] = ()
    permissions: Sequence[str] = ()
    unknowns: Sequence[str] = ()
    evidence: Sequence[Mapping[str, Any]] = ()


@dataclass(frozen=True)
class ToolDescriptor:
    name: str
    description: str
    operations: tuple[str, ...] = ("call",)
    mutating: bool = False
    required_permission: str = "iris:read"
    target_types: tuple[str, ...] = ("iris-tool",)


@dataclass
class ActionResult:
    status: str
    tool_name: str | None = None
    target: str | None = None
    operation: str | None = None
    data: Any = None
    resource_id: str | None = None
    error: str | None = None
    evidence: list[Mapping[str, Any]] = field(default_factory=list)


@dataclass
class VerificationResult:
    status: str
    verified: bool = False
    independent: bool = False
    checks: list[Mapping[str, Any]] = field(default_factory=list)
    readback: Any = None
    limitations: list[str] = field(default_factory=list)


@dataclass
class Checkpoint:
    work_id: str
    stage: str
    status: str
    target: str
    action_result: Mapping[str, Any]
    verification: Mapping[str, Any]
    evidence: list[Mapping[str, Any]]
    unresolved: list[str]
    next_action: str


@dataclass
class WorkflowResult:
    work_item: WorkItem
    status: Status
    stage_history: list[str] = field(default_factory=list)
    context: ContextSnapshot | None = None
    selected_tool: ToolDescriptor | None = None
    action_result: ActionResult | None = None
    verification: VerificationResult | None = None
    checkpoint: Any = None
    delivery: Any = None
    unresolved: list[str] = field(default_factory=list)
    feedback_classification: str = "NO_NEW_FEEDBACK"
    handoff: Any = None

    def to_dict(self) -> dict[str, Any]:
        def convert(value: Any) -> Any:
            if isinstance(value, Enum):
                return value.value
            if hasattr(value, "__dataclass_fields__"):
                return {key: convert(item) for key, item in asdict(value).items()}
            if isinstance(value, Mapping):
                return {str(key): convert(item) for key, item in value.items()}
            if isinstance(value, (list, tuple)):
                return [convert(item) for item in value]
            return value
        return convert(self)
