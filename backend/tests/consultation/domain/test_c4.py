import asyncio
from dataclasses import replace
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import Base
from app.models.consultation_learning import Attempt, Grade, LearningState, ReviewEvent
from app.schemas.consultation.contracts import ModelResponse, RoleTask
from app.services.consultation.domain.cases import CASES, load_case
from app.services.consultation.domain.handlers import grader, inspector
from app.services.consultation.domain.state import (
    SessionBinding, apply_result, freeze_grade, seed_case,
)
from app.services.consultation.runtime.roles import RoleContext, run_role
from app.services.consultation.runtime.testing import FakeModelClient


EXPECTED = json.loads((CASES / "expected.json").read_text(encoding="utf-8"))
BLIND = {"solution": "若零假设成立，当前或更极端结果的概率为 3%，拒绝零假设。"}
FULL = {"premise": "假定零假设成立", "probability": "出现当前结果或更极端结果的概率是 3%",
        "reason": "原答覆盖 R1 两项要求。", "uncertain": False}
PARTIAL = dict(FULL, premise=None, reason="原答未说明零假设成立。")


def runtime(*outputs):
    client = FakeModelClient([ModelResponse(usage_id=f"u{i}", output=output)
                              for i, output in enumerate(outputs)])
    ctx = RoleContext(client)
    ctx.register("inspector", inspector)
    ctx.register("grader", grader)
    return ctx


def task(case, inspection=None, sid="s"):
    return RoleTask(task_id="g" if inspection else "i", session_id=sid,
                    constraint_version=1, refs=["grade_01"],
                    input={"case": case.model_dump(), "challenge": EXPECTED["challenge"],
                           "inspection": inspection.model_dump() if inspection else None})


async def run(case, *outputs):
    ctx = runtime(*outputs)
    inspection = await run_role("inspector", task(case), ctx)
    result = await run_role("grader", task(case, inspection), ctx)
    return inspection, result, ctx.model_client.requests


async def database(check):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await check(async_sessionmaker(engine, expire_on_commit=False))
    finally:
        await engine.dispose()


@pytest.mark.parametrize("name,outputs", [
    ("overturn", [BLIND, FULL, FULL]),
    ("uphold", [BLIND, PARTIAL, PARTIAL]),
    ("pending", [BLIND]),
])
def test_end_to_end(name, outputs):
    async def check(factory):
        case = await load_case("c4", name)
        binding = SessionBinding("s", "student", "course", case)
        expected = EXPECTED[name]
        async with factory.begin() as db:
            state = await seed_case(binding, db)
            assert state.active_grade_id == "grade_01"
            frozen = await freeze_grade(binding, db)
            assert frozen == await freeze_grade(binding, db)
            assert frozen.before["pvalue"] == "weak"
            assert frozen.after["pvalue"] == "needs_review"
            assert frozen.active_grade_id is None
            assert frozen.after["pvalue_review"]["next_review_at"] is None

        inspection, result, requests = await run(case, *outputs)
        assert len(requests) == len(outputs)
        assert json.loads(requests[0].prompt.split("\n", 1)[1]) == {"stem": case.question["stem"]}
        assert inspection.usage_refs + result.usage_refs == [f"u{i}" for i in range(len(outputs))]
        assert inspection.payload["solution"] == BLIND["solution"]
        assert inspection.task_id in result.artifact_refs
        assert inspection.payload["verdict"] == result.payload["verdict"] == name
        assert result.payload["score"] == expected["score"]
        assert "att_01.answer" in result.evidence_refs
        if name == "pending":
            assert result.status == "blocked" and "R1" in result.message
            assert "q_c4_v1.R1" not in result.evidence_refs
        else:
            assert result.status == "ok" and "q_c4_v1.R1" in result.evidence_refs
            assert result.payload["points"]["R2"] == 1
            assert BLIND["solution"] in requests[1].prompt
            assert case.answer in requests[2].prompt
        async with factory.begin() as db:
            change = await apply_result(result, binding, db)
            assert change.before == frozen.after
            assert change.after["pvalue"] == expected["pvalue"]
            assert change.withdrawn_ids == expected["withdrawn"]
            assert change.after["mean"] == "mastered"
            assert change.after["pvalue_review"]["next_review_at"] == {
                "overturn": "2026-12-29", "uphold": "2026-12-27", "pending": None,
            }[name]
            assert change.after["misconceptions"][0]["status"] == (
                "withdrawn" if name == "overturn" else "open")
        async with factory.begin() as db:
            assert await apply_result(result, binding, db) == change
            assert (await db.get(Attempt, "s")).case_data["answer"] == case.answer
            assert (await db.get(Grade, ("s", "grade_01"))).data == case.initial_grade
            assert await db.scalar(select(func.count()).select_from(ReviewEvent)) == 2
            assert await db.scalar(select(func.count()).select_from(Grade)) == (
                2 if name == "overturn" else 1)
            state = await db.get(LearningState, "s")
            assert state.current == change.after
            if name == "pending":
                assert state.active_grade_id is None
            else:
                grade = await db.get(Grade, ("s", state.active_grade_id))
                assert grade.data["score"] == expected["score"]
                assert grade.data["attempt_id"] == "att_01"
                assert grade.previous_id == ("grade_01" if name == "overturn" else None)
    asyncio.run(database(check))


def test_variant_is_not_a_decision_and_snapshots_are_independent():
    async def check():
        case = await load_case("c4", "uphold")
        case.variant = "overturn"
        case.learner_state["mean"] = "weak"
        assert (await load_case("c4", "uphold")).learner_state["mean"] == "mastered"
        _, result, requests = await run(case, BLIND, PARTIAL, PARTIAL)
        assert result.payload["verdict"] == "uphold"
        assert all("overturn" not in req.prompt for req in requests)
        for args in [("c4", "../"), ("wrong", "pending")]:
            with pytest.raises(ValueError):
                await load_case(*args)
    asyncio.run(check())


@pytest.mark.parametrize("outputs", [
    [BLIND, FULL, PARTIAL], [BLIND, dict(FULL, premise="伪造的证据")],
    [BLIND, dict(FULL, premise="拒绝零假设")],
    [BLIND, dict(FULL, probability="0.03 小于 0.05")],
    [BLIND, PARTIAL],
    [BLIND, dict(FULL, uncertain=True)], [BLIND, FULL, dict(FULL, uncertain=True)],
])
def test_uncertain_or_disputed_evidence(outputs):
    async def check():
        case = await load_case("c4", "overturn")
        _, result, _ = await run(case, *outputs)
        assert result.status == "blocked" and result.payload["score"] is None
    asyncio.run(check())


def test_missing_rubric_and_model_errors():
    async def check():
        case = await load_case("c4", "overturn")
        case.rubric = None
        item, result, _ = await run(case, BLIND)
        assert item.status == result.status == "blocked"
        item, result, _ = await run(case, {"unexpected": 1})
        assert item.status == result.status == "error"
        with pytest.raises(RuntimeError):
            await inspector(task(case), runtime())
    asyncio.run(check())


def test_assessment_retries_missing_uncertainty_with_schema():
    async def check():
        case = await load_case("c4", "overturn")
        incomplete = {key: value for key, value in FULL.items() if key != "uncertain"}
        _, result, requests = await run(case, BLIND, FULL, incomplete, FULL)
        assert result.status == "ok"
        assert result.usage_refs == ["u2", "u3"]
        assert '"required"' in requests[3].prompt
        assert '"uncertain"' in requests[3].prompt

        _, failed, requests = await run(case, BLIND, FULL, incomplete, incomplete)
        assert failed.status == "error"
        assert failed.payload["score"] is None
        assert len(requests) == 4

    asyncio.run(check())


def test_unrelated_evidence_and_rollback():
    async def check(factory):
        case = await load_case("c4", "overturn")
        case.learner_state["misconceptions"][0]["depends_on"].append("other")
        binding = SessionBinding("s", "u", "c", case)
        _, result, _ = await run(case, BLIND, FULL, FULL)
        async with factory() as db:
            change = await apply_result(result, binding, db)
            assert change.after["pvalue"] == "weak"
            assert change.withdrawn_ids == ["grade_01"]
            assert change.after["misconceptions"][0]["depends_on"] == ["other"]
            await db.rollback()
        async with factory() as db:
            assert await db.get(Attempt, "s") is None
    asyncio.run(database(check))


def test_reject_stale_foreign_and_duplicate_writes():
    async def check(factory):
        case = await load_case("c4", "overturn")
        binding = SessionBinding("s", "u", "c", case)
        item, result, _ = await run(case, BLIND, FULL, FULL)
        with pytest.raises(ValueError):
            await grader(task(case, item, sid="other"), runtime())
        async with factory.begin() as db:
            with pytest.raises(ValueError):
                await apply_result(item, binding, db)
            with pytest.raises(ValueError):
                await apply_result(result, replace(binding, constraint_version=2), db)
            await apply_result(result, binding, db)
            with pytest.raises(PermissionError):
                await seed_case(replace(binding, user_id="other"), db)
            with pytest.raises(ValueError):
                await apply_result(result.model_copy(update={"task_id": "g2"}), binding, db)
            with pytest.raises(ValueError):
                await apply_result(result.model_copy(update={"message": "changed"}), binding, db)
    asyncio.run(database(check))


def test_missing_material_and_suspended_inspection():
    async def check(factory):
        case = await load_case("c4", "overturn")
        case.materials = []
        binding = SessionBinding("s", "u", "c", case)
        item = await inspector(task(case), runtime(BLIND))
        assert item.payload["missing"] == ["mat_c4"]
        async with factory.begin() as db:
            change = await apply_result(item, binding, db)
            assert change.active_grade_id is None
            assert change.after["pvalue"] == "needs_review"
            assert change.after["misconceptions"][0]["status"] == "open"
    asyncio.run(database(check))


def test_two_sessions_do_not_share_grades():
    async def check(factory):
        case = await load_case("c4", "overturn")
        binding = SessionBinding("s", "u", "c", case)
        _, result, _ = await run(case, BLIND, FULL, FULL)
        async with factory.begin() as db:
            other = await seed_case(replace(binding, session_id="s2", user_id="u2"), db)
            forged = result.model_copy(deep=True)
            forged.payload["score"] = 10
            with pytest.raises(ValueError):
                await apply_result(forged, binding, db)
            await apply_result(result, binding, db)
            assert other.active_grade_id == "grade_01" and other.current["pvalue"] == "weak"
            assert await db.get(Grade, ("s2", "grade_02")) is None
    asyncio.run(database(check))
