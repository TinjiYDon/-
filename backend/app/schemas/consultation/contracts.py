"""Shared contracts between the consultation runtime and educational roles."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


Role = Literal["coach", "knowledge", "author", "inspector", "grader", "verifier"]
C4Variant = Literal["overturn", "uphold", "pending"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RoleTask(Contract):
    task_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    constraint_version: int = Field(ge=1)
    input: dict[str, Any]
    refs: list[str]


class RoleResult(Contract):
    task_id: str = Field(min_length=1)
    role: Role
    status: Literal["ok", "blocked", "error"]
    message: str = Field(min_length=1)
    payload: dict[str, Any]
    artifact_refs: list[str]
    claim_refs: list[str]
    evidence_refs: list[str]
    usage_refs: list[str]


class CaseInput(Contract):
    case_id: str
    variant: C4Variant
    question: dict[str, Any]
    answer: str
    rubric: dict[str, str] | None
    initial_grade: dict[str, Any]
    learner_state: dict[str, Any]
    materials: list[dict[str, Any]] = Field(default_factory=list)


class StateChange(Contract):
    before: dict[str, Any]
    after: dict[str, Any]
    active_grade_id: str | None
    withdrawn_ids: list[str]
    evidence_refs: list[str]


class ModelRequest(Contract):
    role: Role
    task_id: str
    prompt: str = Field(min_length=1)
    max_tokens: int | None = Field(default=None, ge=1)


class ModelResponse(Contract):
    usage_id: str = Field(min_length=1)
    output: dict[str, Any]
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
