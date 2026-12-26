"""HTTP types for the C4 consultation flow."""
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from app.schemas.consultation.contracts import C4Variant, Contract, StateChange


RequestId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Goal = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
ChallengeText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]
SessionStatus = Literal["ready", "processing", "completed", "needs_review", "failed"]


class ConsultationCreate(Contract):
    case_id: Literal["c4"]
    variant: C4Variant
    mode: Literal["preview", "study", "review"]
    goal: Goal


class ConsultationCreated(Contract):
    session_id: str
    status: SessionStatus
    initial_state: dict[str, Any]


class ConsultationChallenge(Contract):
    request_id: RequestId
    kind: Literal["challenge"]
    content: ChallengeText


class ConsultationAccepted(Contract):
    session_id: str
    request_id: RequestId
    seq: int = Field(ge=1)
    status: Literal["accepted"] = "accepted"


class ConsultationEvent(Contract):
    seq: int = Field(ge=1)
    kind: Literal["challenge", "decision", "receipt", "state_change", "model_call", "error"]
    author: str
    content: str
    refs: list[str]
    payload: dict[str, Any]
    created_at: datetime


class ConsultationSummary(Contract):
    session_id: str
    status: SessionStatus
    initial_state: dict[str, Any]
    verdict: C4Variant | None = None
    state_change: StateChange | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    unresolved: list[str] = Field(default_factory=list)
