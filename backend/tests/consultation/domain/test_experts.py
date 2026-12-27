"""Isolated workbench API and group use the same experts. No network or live key."""
import asyncio
import json
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.endpoints import learning
from app.db import session_scope
from app.models.consultation_session import ConsultationSessionRow
from app.schemas.consultation.contracts import ModelResponse, RoleTask
from app.schemas.consultation.phase2 import ImportRef, validate_exchange
from app.schemas.consultation.phase2_http import Answer, Message, ScenarioCreate, ChangeConstraints
from app.services.consultation.domain.artifacts import read_artifact, samples, trace
from app.services.consultation.domain.binding import initial_profile, scenario_context
from app.services.consultation.domain.cases import load_scenario
from app.services.consultation.domain.progress import history, rebuild
from app.services.consultation.domain.state import apply_scenario_result
from app.services.consultation.runtime import scenario, sessions
from app.services.consultation.runtime.roles import run_role
from app.services.consultation.runtime.testing import FakeModelClient

QUOTE = "在零假设成立时"
BLIND = {"choices": ["A"], "reasoning": "假设成立"}
CHECK = {"choices": ["A"], "quote": QUOTE, "reason": "条件正确", "uncertain": False}
VERIFY = dict(relation="support", quote=QUOTE, reason="讲义明确条件")
MAP = dict(concepts=[dict(name="p值", definition="条件概率", prerequisites=[], quote=QUOTE)],
           inferences=[])
DRAFT = dict(stem="p 值计算的前提？", options=dict(A="零假设成立", B="备择假设成立"),
             answer="A", rubric="1分", explanations=dict(A="符合定义", B="条件不同"))
SECOND = dict(DRAFT, stem="p 值是零假设为真的概率吗？", options=dict(A="是", B="否"),
              answer="B", explanations=dict(A="颠倒条件", B="符合定义"))


def mark(error="none"):
    return dict(marks=[dict(criterion="R1", maximum=1, earned=int(error == "none"), reason="逐项比较")],
                error_type=error, feedback="区分条件与结论")


def fake(*outputs):
    return FakeModelClient([ModelResponse(usage_id=f"u{i}", output=o)
                            for i, o in enumerate(outputs)])


def create_body(case, strategy="dynamic"):
    return ScenarioCreate(case_id=case.case_id, mode="review", goal=case.goal,
                          constraints=case.constraints, strategy=strategy)


async def start(case, ctx, strategy="dynamic", **kw):
    created = await scenario.create("course", "owner", create_body(case, strategy), ctx,
                                    initial_profile(case), **kw)
    return created.session_id


async def step(sid, ctx, event=None):
    event = event or Message(request_id="begin", kind="message", content="开始")
    _, launch = await scenario.submit(sid, "owner", event, ctx)
    assert launch
    await scenario.drive(sid, "owner", ctx, apply_scenario_result)
    async with session_scope() as db:
        return await db.get(ConsultationSessionRow, sid)


def answer(row, text):
    return Answer(request_id=uuid4().hex, kind="answer", content=text, payload=row.summary["artifact"])


def test_real_handlers_in_c1_scheduler(client):
    async def check():
        case = await load_scenario("c1")
        model = fake(MAP, DRAFT, BLIND, CHECK, mark("concept"), VERIFY, SECOND,
                     dict(BLIND, choices=["B"]), dict(CHECK, choices=["B"]), mark())
        ctx = scenario_context(model, case)
        sid = await start(case, ctx)
        first = await step(sid, ctx)
        assert first.status == "waiting", first.summary
        assert json.loads(model.requests[1].prompt.splitlines()[-1])["concepts"] == MAP["concepts"]
        assert json.loads(model.requests[2].prompt.splitlines()[-1]) == {
            "stem": DRAFT["stem"], "options": DRAFT["options"]}
        second = await step(sid, ctx, answer(first, "B"))
        assert second.status == "waiting", second.summary
        assert second.summary["profile"]["misconceptions"][0]["status"] == "verifying"
        final = await step(sid, ctx, answer(second, "B"))
        profile = final.summary["profile"]
        assert final.status == "completed"
        assert profile["p_value"] == "consolidating" and profile["mean"] == "mastered"
        assert profile["misconceptions"][0]["status"] == "consolidated"
        assert profile["reviews"]["p_value"]["next_review_at"] == "2026-12-30"
        async with session_scope() as db:
            rows = await history(db, sid)
            assert [r.result["entry"]["action"] for r in rows] == [
                "map", "draft", "inspect", "grade", "verify", "draft", "inspect", "grade"]
            assert len(model.requests) == 10
            detail = await trace(db, sid, "owner", rows[-1].task_id)
            assert detail.event_refs and detail.source_refs
            with pytest.raises(LookupError):
                await trace(db, sid, "other", rows[-1].task_id)
    asyncio.run(check())


@pytest.mark.parametrize("strategy", ["dynamic", "round_robin"])
def test_c3_revision(client, strategy):
    async def check():
        case = await load_scenario("c3")
        bad = case.artifacts[0]
        model = fake(dict(BLIND, choices=["A", "C"]), dict(CHECK, choices=["A", "C"],
                     reason="A、C 等价"), DRAFT, BLIND, CHECK, mark())
        ctx = scenario_context(model, case)
        sid = await start(case, ctx, strategy, artifact={"artifact_id": bad.artifact_id, "version": 1},
                          stem=bad.data["stem"])
        ready = await step(sid, ctx)
        assert ready.status == "waiting", ready.summary
        assert ready.summary["artifact"] == {"artifact_id": "q_0099", "version": 2}
        assert "A、C 等价" in model.requests[2].prompt
        log = await sessions.list_events(sid, "owner", 0)
        assert all("A、C 等价" not in e.content for e in log)
        async with session_scope() as db:
            rows = await history(db, sid)
            hidden = await trace(db, sid, "owner", rows[0].task_id)
            assert not hidden.source_refs and len(hidden.versions) == 2
        final = await step(sid, ctx, answer(ready, "A"))
        assert final.status == "completed"
    asyncio.run(check())


@pytest.mark.parametrize("strategy", ["dynamic", "round_robin"])
def test_c2_replan(client, strategy):
    async def check():
        case = await load_scenario("c2")
        model = fake(*([MAP] if strategy == "round_robin" else []), DRAFT, BLIND, CHECK)
        ctx = scenario_context(model, case)
        sid = await start(case, ctx, strategy)
        change = ChangeConstraints.model_validate(case.script[0]["event"])
        ready = await step(sid, ctx, change)
        assert ready.status == "waiting" and ready.constraint_version == 2
        assert ready.summary["plan"]["cancelled_refs"] == ["study-errors"]
        assert ready.summary["profile"]["prior_attempts"][0]["artifact_id"] == "att1"
        _, replay = await scenario.submit(sid, "owner", change, ctx)
        assert not replay
    asyncio.run(check())


@pytest.mark.parametrize("relation", ["support", "conflict", "insufficient"])
def test_verifier(relation):
    async def check():
        case = await load_scenario("c1")
        model = fake(dict(VERIFY, relation=relation, quote="" if relation == "insufficient" else QUOTE))
        task = RoleTask(task_id="t", session_id="s", constraint_version=1, refs=[],
                        input={"action": "verify", "params": {"claim": "原假设成立", "topic": "p_value"}})
        result = await run_role("verifier", task, scenario_context(model, case))
        assert validate_exchange(task, result).verdict == (
            "pending" if relation == "insufficient" else relation)
    asyncio.run(check())


def test_api_private_run_and_versioned_grading(client):
    course = client.post("/api/v1/courses", json={"title": "课程A"}).json()["id"]
    uid = client.get("/api/v1/auth/me").json()["user_id"]
    app = FastAPI()
    app.include_router(learning.router, prefix="/api/v1")
    api = TestClient(app)
    api.headers.update(client.headers)
    sample = samples()[0]
    m = sample["material"]
    model = fake(DRAFT, BLIND, dict(CHECK, quote=m["text"]), mark())
    app.dependency_overrides[learning.provider] = lambda: (model, "test")

    def post(role, action, params, rid=None):
        return api.post(f"/api/v1/courses/{course}/agents/{role}/runs",
                        json=dict(request_id=rid or uuid4().hex, refs=[m["id"]],
                                  input=dict(action=action, params=params)))

    def get_ref(result):
        artifact, = result["artifacts"]
        return dict(artifact_id=artifact["artifact_id"], version=artifact["version"],
                    run_id=result["run_id"])

    catalog = api.get("/api/v1/learning/samples").json()
    assert len({x["course"] for x in catalog}) == 5
    assert "answer" not in json.dumps(catalog)
    params = dict(topic=m["topic"], materials=[m])
    draft = post("author", "draft", params, "unique").json()
    assert post("author", "draft", params, "unique").json() == draft
    assert len(model.requests) == 1
    assert post("author", "draft", {}, "unique").status_code == 409
    ref = get_ref(draft)
    assert post("grader", "grade", dict(import_ref=ref, answer="A")).status_code == 409
    checked = post("inspector", "inspect", dict(import_ref=ref)).json()
    assert checked["result"]["payload"]["verdict"] == "approve"
    assert "rubric" not in json.dumps(checked) and "answer" not in json.dumps(checked)
    assert checked["usage"]["calls"] == 2 and checked["usage"]["input_tokens"] is None
    grade = post("grader", "grade", dict(import_ref=get_ref(checked), answer="A", hint_used=True)).json()
    assert grade["result"]["payload"]["details"]["hint_used"]
    assert post("grader", "map", params).status_code == 422

    async def read():
        async with session_scope() as db:
            artifact = await read_artifact(user_id=uid, course_id=course, ref=ImportRef(**ref), db=db)
            assert artifact.data["answer"] == "A"
            for who, where, version in [("other", course, 1), (uid, "other", 1), (uid, course, 9)]:
                with pytest.raises(LookupError):
                    await read_artifact(user_id=who, course_id=where, db=db,
                                        ref=ImportRef(**dict(ref, version=version)))
    asyncio.run(read())
    api.headers.clear()
    assert api.get("/api/v1/learning/samples").status_code == 401


def test_rebuild_by_distinct_days_and_withdrawal():
    def grade(n, day, hint=False, error="none"):
        return dict(id=n, topic="t", action="grade", artifact={}, day=f"2026-12-{day}",
                    verdict="correct" if error == "none" else "wrong", error_type=error,
                    hint_used=hint, attempt_id=n)
    def replay(*events, withdrawn=()):
        return rebuild({"t": "untested"}, events, "t", withdrawn)[0]
    a, b, c = grade("a", 10), grade("b", 11), grade("c", 12)
    assert replay(a, grade("d", 10))["t"] == "consolidating"
    assert replay(a, b)["reviews"]["t"]["next_review_at"] == "2026-12-18"
    assert replay(a, b, c)["reviews"]["t"]["next_review_at"] == "2026-12-26"
    assert replay(a, b, grade("d", 15, True))["reviews"]["t"]["next_review_at"] == "2026-12-16"
    wrong = grade("wrong", 12, error="calculation")
    assert replay(a, b, wrong)["t"] == "weak"
    assert not replay(a, b, wrong)["misconceptions"]
    assert replay(a, b, wrong, withdrawn=["wrong"])["t"] == "mastered"


@pytest.mark.parametrize("choices,quote,expected", [
    (["A"], QUOTE, "approve"), (["B"], QUOTE, "reject"),
    (["A"], "不存在的讲义摘录", "pending"),
])
def test_inspect_key_and_quote(choices, quote, expected):
    async def check():
        case = await load_scenario("c1")
        item = case.artifacts[0]
        ref = item.model_dump(include={"artifact_id", "version"})
        model = fake(dict(BLIND, choices=choices), dict(CHECK, choices=choices, quote=quote))
        task = RoleTask(task_id="t", session_id="s", constraint_version=1, refs=[],
                        input={"action": "inspect", "params": {"topic": "p_value", "artifact": ref,
                               "feedback": "不可见", "answer": "不可见"}})
        result = await run_role("inspector", task, scenario_context(model, case))
        assert validate_exchange(task, result).verdict == expected
        assert "不可见" not in model.requests[0].prompt
    asyncio.run(check())


def test_cycles_and_bad_evidence_never_become_a_map():
    async def check():
        case = await load_scenario("c1")
        for override, status in [({"prerequisites": ["p值"]}, "error"), ({"quote": "非法引用"}, "blocked")]:
            graph = dict(MAP, concepts=[dict(MAP["concepts"][0], **override)])
            task = RoleTask(task_id="t", session_id="s", constraint_version=1, refs=[],
                            input={"action": "map", "params": {"topic": "p_value"}})
            result = await run_role("knowledge", task, scenario_context(fake(graph), case))
            assert result.status == status
    asyncio.run(check())


@pytest.mark.parametrize("error,hint", [
    ("none", False), ("none", True), ("concept", False), ("calculation", False),
])
def test_grade_only_concept_errors_suggest_misconceptions(error, hint):
    async def check():
        from app.services.consultation.domain.handlers import grader
        from app.services.consultation.runtime.roles import RoleContext
        case = await load_scenario("c1")
        params = dict(topic="p_value", materials=case.materials, hint_used=hint,
                      answer="A" if error == "none" else "B", question=case.artifacts[0].data,
                      artifact={"artifact_id": "q_c1_a", "version": 1})
        task = RoleTask(task_id="t", session_id="s", constraint_version=1, refs=[],
                        input={"action": "grade", "params": params})
        ctx = RoleContext(fake(mark(error)))
        assert (await grader(task, ctx)).status == "blocked"
        task.input["params"]["question"]["status"] = "approved"
        result = await grader(task, ctx)
        data = validate_exchange(task, result).details
        assert data["hint_used"] == hint
        assert bool(data["misconception"]) == (error == "concept")
    asyncio.run(check())
