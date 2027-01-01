from typing import Any
from pydantic import BaseModel, Field

class TaskRequest(BaseModel):
    skill_id: str
    input: dict[str, Any] = Field(default_factory=dict)
    requested_permissions: list[str] = Field(default_factory=list)

class TaskResult(BaseModel):
    task_id: str
    status: str
    skill_id: str
    tool_id: str
    output: dict[str, Any] = Field(default_factory=dict)
    evidence_id: str | None = None
    error: str | None = None
