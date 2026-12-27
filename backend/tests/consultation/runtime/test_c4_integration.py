import asyncio

import pytest

from app import db
from app.api.v1.endpoints import consultations
from app.models.consultation_learning import Grade, LearningState
from app.schemas.consultation.contracts import ModelResponse
from app.services.consultation.runtime.testing import FakeModelClient


@pytest.mark.parametrize(("variant", "grade_id", "phase", "call_count"), [
    ("overturn", "grade_02", "resolved", 5),
    ("uphold", "grade_01", "resolved", 5),
    ("pending", None, "suspended", 3),
])
def test_b1_roles_and_state_through_c4_api(client, monkeypatch, variant, grade_id, phase, call_count):
    assessment = {
        "premise": None if variant == "uphold" else "假定零假设成立",
        "probability": "出现当前结果或更极端结果的概率是 3%",
        "reason": "按原答核对 R1。", "uncertain": False, "provider_extra": "ignored",
    }
    after_inspection = {
        "overturn": "regrade", "uphold": "restore", "pending": "defer",
    }[variant]
    follow_up = ModelResponse(
        usage_id="coach-follow-up", output={"action": after_inspection, "reason": "依据质检回执。"}
    )
    responses = [
        ModelResponse(usage_id="coach-start", output={"action": "inspect", "reason": "收到质疑。"}),
        ModelResponse(usage_id="blind", output={"solution": "零假设成立时的尾部概率。"}),
    ]
    if variant == "pending":
        responses.append(follow_up)
    else:
        responses.extend([
            ModelResponse(usage_id="inspect", output=assessment, input_tokens=30, output_tokens=12),
            follow_up,
            ModelResponse(usage_id="grade", output=assessment, input_tokens=31, output_tokens=12),
        ])
    model = FakeModelClient(responses)
    monkeypatch.setattr(consultations, "configured_model", lambda: model)
    course = client.post("/api/v1/courses", json={"title": "C4 integration"}).json()
    created = client.post(f"/api/v1/courses/{course['id']}/consultations", json={
        "case_id": "c4", "variant": variant, "mode": "review", "goal": "复核评分",
    })
    assert created.status_code == 201
    session_id = created.json()["session_id"]
    root = f"/api/v1/consultations/{session_id}"
    body = {"request_id": "c4-review", "kind": "challenge", "content": "请核对 R1"}
    accepted = client.post(f"{root}/events", json=body)
    assert accepted.status_code == 202
    assert client.post(f"{root}/events", json=body).json() == accepted.json()

    summary = client.get(f"{root}/summary").json()
    assert summary["verdict"] == variant
    assert summary["state_change"]["active_grade_id"] == grade_id
    assert summary["state_change"]["after"]["mean"] == "mastered"
    assert len(model.requests) == call_count
    assert '"answer"' not in model.requests[1].prompt
    assert '"rubric"' not in model.requests[1].prompt
    events = client.get(f"{root}/events").json()
    calls = [item["payload"] for item in events if item["kind"] == "model_call"]
    assert len(calls) == call_count
    assert all(call["source"] == "model" for call in calls)
    receipts = [item["payload"] for item in events if item["kind"] in {"decision", "receipt"}]
    assert [ref for receipt in receipts for ref in receipt["usage_refs"]] == [
        call["usage_id"] for call in calls
    ]

    async def check_persisted_grade():
        async with db.session_scope() as session:
            state = await session.get(LearningState, session_id)
            assert state.phase == phase
            assert state.active_grade_id == grade_id
            old_grade = await session.get(Grade, (session_id, "grade_01"))
            assert old_grade.data["score"] == 1
            if variant == "overturn":
                assert summary["state_change"]["withdrawn_ids"] == ["grade_01", "mis_01"]
                new_grade = await session.get(Grade, (session_id, "grade_02"))
                assert new_grade.previous_id == "grade_01"
                assert new_grade.data["score"] == 2

    asyncio.run(check_persisted_grade())
