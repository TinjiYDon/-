"""Proposed HTTP boundaries, separate from the active C4-only routes."""
from typing import Annotated, Literal

from pydantic import Field

from .contracts import Contract, Role, RoleResult
from .phase2 import (
    Artifact, ArtifactRef, ConstraintPatch, Constraints, ImportRef, Key, Plan,
    Positive, ScenarioId, Strategy, TaskInput,
)
from .session import (
    ChallengeText, ConsultationChallenge, ConsultationCreate, ConsultationEvent,
    Goal, RequestId, SessionStatus,
)


class ScenarioCreate(Contract):
    case_id: ScenarioId
    mode: Literal["preview", "study", "review"]
    goal: Goal
    strategy: Strategy = "dynamic"
    constraints: Constraints
    imports: list[ImportRef] = Field(default_factory=list)


class ReviewCreate(ConsultationCreate):
    strategy: Strategy = "dynamic"


CreateRequest = Annotated[ScenarioCreate | ReviewCreate, Field(discriminator="case_id")]


class ScenarioCreated(Contract):
    session_id: Key
    status: SessionStatus
    initial_state: dict
    constraint_version: Positive


class UserEvent(Contract):
    request_id: RequestId


class Message(UserEvent):
    kind: Literal["message"]
    content: ChallengeText


class ChangeConstraints(UserEvent):
    kind: Literal["change_constraints"]
    content: ChallengeText
    payload: ConstraintPatch


class Direct(UserEvent):
    kind: Literal["direct"]
    content: ChallengeText
    payload: Role


class Answer(UserEvent):
    kind: Literal["answer"]
    content: ChallengeText
    payload: ArtifactRef


class Control(UserEvent):
    kind: Literal["pause", "resume", "finish"]
    content: str = ""


EventRequest = Annotated[
    ConsultationChallenge | Message | ChangeConstraints | Direct | Answer | Control,
    Field(discriminator="kind"),
]


class ScenarioEvent(ConsultationEvent):
    kind: Literal["challenge", "message", "change_constraints", "direct", "answer",
                  "pause", "resume", "finish", "decision", "receipt", "state_change",
                  "model_call", "error", "plan", "stale", "noop", "summary"]


class Usage(Contract):
    calls: int = Field(ge=0)
    input_tokens: int | None = Field(ge=0)
    output_tokens: int | None = Field(ge=0)
    source: Literal["demo", "model", "test"]


class RunRequest(Contract):
    request_id: RequestId
    input: TaskInput
    refs: list[Key]


class RunResponse(Contract):
    run_id: Key
    result: RoleResult
    artifacts: list[Artifact]
    usage: Usage


class Trace(Contract):
    record_id: Key
    claim: Key
    relation: Literal["support", "conflict", "insufficient"]
    status: Literal["accepted", "rejected", "pending"]
    source_refs: list[Key]
    event_refs: list[Key]
    versions: list[ArtifactRef]


class ScenarioSummary(Contract):
    session_id: Key
    status: SessionStatus | Literal["waiting", "paused"]
    strategy: Strategy
    plan: Plan | None
    outcome: str
    evidence_refs: list[Key]
    unresolved: list[str]
    usage: Usage
    stop_reason: Key | None
