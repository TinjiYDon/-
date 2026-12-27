"""Phase two wire contracts. C4 keeps its original task and result formats."""
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from .contracts import Contract, Role, RoleResult, RoleTask, StateChange

Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Positive = Annotated[int, Field(strict=True, gt=0)]
ScenarioId = Literal["c1", "c2", "c3"]
Strategy = Literal["dynamic", "round_robin"]
Action = Literal["plan", "replan", "summarize", "map", "draft", "revise", "inspect",
                 "grade", "verify"]
ACTION_ROLE: dict[Action, Role] = {
    "plan": "coach", "replan": "coach", "summarize": "coach", "map": "knowledge",
    "draft": "author", "revise": "author", "inspect": "inspector",
    "grade": "grader", "verify": "verifier",
}


class Constraints(Contract):
    scope: list[Key] = Field(min_length=1)
    available_minutes: Positive
    exam_date: date | None = None


class ConstraintPatch(Contract):
    scope: list[Key] | None = Field(default=None, min_length=1)
    available_minutes: Positive | None = None
    exam_date: date | None = None

    @model_validator(mode="after")
    def require_change(self) -> Self:
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("Provide at least one non-null constraint")
        return self


class ArtifactRef(Contract):
    artifact_id: Key
    version: Positive


class ImportRef(ArtifactRef):
    run_id: Key


class Artifact(ArtifactRef):
    kind: Key
    data: dict[str, Any]


class ScenarioInput(Contract):
    case_id: ScenarioId
    goal: Key
    constraints: Constraints
    learner_state: dict[str, Any]
    materials: list[dict[str, Any]]
    artifacts: list[Artifact]
    script: list[dict[str, Any]]
    clock: datetime


class PlanItem(Contract):
    task_id: Key
    topic: Key
    minutes: Positive


class Plan(Contract):
    constraint_version: Positive
    constraints: Constraints
    items: list[PlanItem]
    trigger_refs: list[Key]
    retained_refs: list[Key]
    cancelled_refs: list[Key]
    redo_refs: list[Key]
    reason: Key

    @model_validator(mode="after")
    def check_limits(self) -> Self:
        ids = {item.task_id for item in self.items}
        if len(ids) != len(self.items) or ids.intersection(self.cancelled_refs):
            raise ValueError("Duplicate or cancelled plan task")
        if any(item.topic not in self.constraints.scope for item in self.items):
            raise ValueError("Topic outside scope")
        if sum(item.minutes for item in self.items) > self.constraints.available_minutes:
            raise ValueError("Plan exceeds available minutes")
        return self


class TaskInput(Contract):
    action: Action
    params: dict[str, Any]


class ResultPayload(Contract):
    action: Action
    artifact: ArtifactRef | None = None
    verdict: Key | None = None
    suggestion: Key | None = None
    details: dict[str, Any] = Field(default_factory=dict)


def validate_exchange(task: RoleTask, result: RoleResult) -> ResultPayload:
    """Validate the phase two envelope without changing run_role's dict interface."""
    request = TaskInput.model_validate(task.input)
    reply = ResultPayload.model_validate(result.payload)
    if task.task_id != result.task_id or ACTION_ROLE[request.action] != result.role:
        raise ValueError("Wrong task or role")
    if request.action != reply.action:
        raise ValueError("Wrong action")
    if reply.artifact and reply.artifact.artifact_id not in result.artifact_refs:
        raise ValueError("Missing artifact reference")
    if reply.action == "inspect" and result.status != "error":
        expected = ArtifactRef.model_validate(request.params.get("artifact"))
        if reply.artifact != expected:
            raise ValueError("Inspection targets a different artifact or version")
    if result.status == "ok" and reply.action == "inspect":
        if reply.verdict not in ("approve", "reject") or not reply.artifact or not result.evidence_refs:
            raise ValueError("Inspection requires decision, version and evidence")
    if reply.verdict in ("approve", "reject") and (
        result.status != "ok" or reply.action != "inspect"
    ):
        raise ValueError("Only completed inspections can approve or reject")
    if (reply.verdict == "pending") != (result.status == "blocked"):
        raise ValueError("Blocked tasks must be pending")
    return reply


class ScenarioChange(Contract):
    artifact_refs: list[ArtifactRef]
    claim_refs: list[Key]
    state_change: StateChange | None = None
