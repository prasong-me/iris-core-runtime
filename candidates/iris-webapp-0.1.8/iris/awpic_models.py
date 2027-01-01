from pydantic import BaseModel, Field, ConfigDict

class AWPICCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    goal: str = Field(min_length=1, max_length=4000)
    recipient: str = Field(min_length=1, max_length=200)
    recipient_role: str = Field(default="AI_WORKER", max_length=80)
    instructions: str = Field(min_length=1, max_length=20000)
    parent_task_id: str | None = Field(default=None, max_length=200)
    scope: str = Field(default="", max_length=4000)
    exclusions: str = Field(default="", max_length=4000)
    permissions: list[str] = Field(default_factory=list, max_length=50)
    prerequisites: list[str] = Field(default_factory=list, max_length=50)
    context_refs: list[str] = Field(default_factory=list, max_length=100)
    expected_outputs: list[str] = Field(default_factory=list, max_length=50)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=50)
    checklist: list[str] = Field(default_factory=list, max_length=100)

class ChecklistUpdateRequest(BaseModel):
    completed: bool

class AWPICAssignRequest(BaseModel):
    recipient: str = Field(min_length=1, max_length=200)
