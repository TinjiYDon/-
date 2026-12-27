import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.consultation.contracts import RoleResult, RoleTask
from app.schemas.consultation.phase2 import Plan, ScenarioInput, validate_exchange
from app.schemas.consultation.phase2_http import (
    CreateRequest, EventRequest, ReviewCreate, ScenarioCreate,
)
from app.schemas.consultation.session import ConsultationChallenge, ConsultationCreate

samples = json.loads((Path(__file__).parents[1] / "fixtures/phase2.json").read_text("utf8"))
create = TypeAdapter(CreateRequest)
event = TypeAdapter(EventRequest)


@pytest.mark.parametrize("variant", ["overturn", "uphold", "pending"])
def test_original_c4(variant):
    body = dict(case_id="c4", variant=variant, mode="review", goal="review")
    assert isinstance(create.validate_python(body), ReviewCreate)
    assert create.validate_python(body).model_dump(exclude_unset=True) == body
    assert ConsultationCreate.model_validate(body).model_dump() == body
    challenge = dict(request_id="req1", kind="challenge", content="R1")
    assert event.validate_python(challenge) == ConsultationChallenge(**challenge)


def test_scenario_and_c2_plans():
    case = ScenarioInput.model_validate(samples["scenario"])
    assert isinstance(create.validate_python(samples["create"]), ScenarioCreate)
    change = event.validate_python(case.script[0]["event"])
    before, after = map(Plan.model_validate, samples["plans"])
    assert before.constraints == case.constraints
    assert after.constraint_version == before.constraint_version + 1
    assert change.request_id in after.trigger_refs
    assert after.constraints.model_dump() == change.payload.model_dump()
    assert after.cancelled_refs == ["t2"] and "att1" in after.retained_refs


@pytest.mark.parametrize("sample", samples["exchanges"])
def test_receipts(sample):
    task = RoleTask.model_validate(sample["task"])
    result = RoleResult.model_validate(sample["result"])
    reply = validate_exchange(task, result)
    assert reply.artifact.model_dump() == task.input["params"]["artifact"]
    with pytest.raises(ValueError):
        validate_exchange(task, result.model_copy(update={"role": "coach"}))
    with pytest.raises(ValueError):
        validate_exchange(task, result.model_copy(update={
            "status": "ok" if result.status == "blocked" else "blocked"
        }))


@pytest.mark.parametrize("payload", [{}, {"scope": []}, {"available_minutes": 0},
                                     {"exam_date": "tomorrow"}, {"role": "coach"}])
def test_bad_constraint_change(payload):
    with pytest.raises(ValidationError):
        event.validate_python(dict(samples["change"], payload=payload))


@pytest.mark.parametrize("topic,minutes", [("errors", 10), ("p_value", 31)])
def test_plan_limits(topic, minutes):
    with pytest.raises(ValidationError):
        Plan.model_validate(dict(samples["plans"][1], items=[
            dict(task_id="t3", topic=topic, minutes=minutes)
        ]))


@pytest.mark.parametrize("override", [
    {"variant": "pending"}, {"strategy": "model"}, {"case_id": "c4"},
    {"imports": [{"artifact_id": "q", "version": 1}]},
])
def test_invalid_create(override):
    with pytest.raises(ValidationError):
        create.validate_python({**samples["create"], **override})


@pytest.mark.parametrize("kind,payload", [
    ("message", None), ("pause", None), ("resume", None), ("finish", None),
    ("direct", "author"), ("answer", {"artifact_id": "q", "version": 1}),
])
def test_event_variants(kind, payload):
    data = dict(kind=kind, request_id="r", content="test")
    if payload is not None:
        data["payload"] = payload
    assert event.validate_python(data).kind == kind


def test_reject_inspection_of_another_version():
    sample = samples["exchanges"][0]
    task = RoleTask.model_validate(sample["task"])
    result = RoleResult.model_validate(sample["result"])
    result.payload["artifact"] = {"artifact_id": "q_0099", "version": 1}
    with pytest.raises(ValueError, match="version"):
        validate_exchange(task, result)


def test_partial_constraint_change_preserves_omitted_fields():
    data = dict(samples["change"], payload={"available_minutes": 15})
    parsed = event.validate_python(data)
    assert parsed.model_dump(mode="json", exclude_unset=True) == data


def test_six_role_action_mapping():
    from typing import get_args
    from app.schemas.consultation.contracts import Role
    from app.schemas.consultation.phase2 import ACTION_ROLE, Action
    from app.services.consultation.runtime.phase2_ports import (
        ApplyScenarioResult, LoadScenario, ReadArtifact,
    )

    assert set(ACTION_ROLE) == set(get_args(Action))
    assert set(ACTION_ROLE.values()) == set(get_args(Role))
    for port in (ApplyScenarioResult, LoadScenario, ReadArtifact):
        assert callable(port.__call__)
