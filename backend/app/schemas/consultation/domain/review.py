"""B-owned payloads inside the A0 envelopes."""
import hashlib
import json
from typing import Literal

from pydantic import Field

from app.schemas.consultation.contracts import CaseInput, Contract, RoleResult


class ReviewInput(Contract):
    case: CaseInput
    challenge: str = ""
    inspection: RoleResult | None = None


class BlindSolution(Contract):
    solution: str = Field(min_length=1)


class Assessment(Contract):
    # Literal excerpts from the original answer, never from the challenge.
    premise: str | None
    probability: str | None
    reason: str = Field(min_length=1)
    uncertain: bool


class Review(Contract):
    session_id: str
    constraint_version: int
    snapshot: str
    verdict: Literal["overturn", "uphold", "pending"]
    rubric_id: Literal["R1"] = "R1"
    solution: str | None = None
    assessment: Assessment | None = None
    inspection_id: str | None = None
    missing: list[str] = Field(default_factory=list)
    points: dict[str, int] | None = None
    score: int | None = None


def snapshot(case: CaseInput) -> str:
    data = case.model_dump(mode="json", exclude={"variant"})
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
