"""Offline verification of the optional preview and its private artifact boundary."""
import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings
from app.db import Base, session_scope
from app.models.consultation_learning import EducationRecord, ExpertRun
from app.models.consultation_session import ConsultationSessionRow
from app.schemas.consultation.phase2 import ImportRef
from app.schemas.consultation.phase2_http import Message, ScenarioCreate
from app.services.consultation.domain.artifacts import read_artifact
from app.services.consultation.domain.binding import scenario_context
from app.services.consultation.domain.cases import load_scenario
from app.services.consultation.domain.practice import PracticeClient
from app.services.consultation.domain.progress import history, apply_scenario_result
from app.services.consultation.runtime import scenario
from app.schemas.consultation.contracts import RoleResult
from .preview import app


@pytest.fixture
def studio(client, monkeypatch):
    monkeypatch.setattr(settings, "consultation_mode", "demo")
    api = TestClient(app)
    api.headers.update(client.headers)
    uid = api.get("/api/v1/auth/me").json()["user_id"]
    course = api.post("/api/v1/courses", json={"title": "B2"}).json()["id"]
    base = f"/api/v1/courses/{course}/agents"

    def post(role, action, **params):
        res = api.post(f"{base}/{role}/runs", json={
            "request_id": uuid4().hex, "input": {"action": action, "params": params}, "refs": []})
        assert res.is_success, res.text
        reply = res.json()
        assert reply["usage"]["calls"] == 0 and reply["usage"]["source"] == "demo"
        assert api.get(f'{base}/runs/{reply["run_id"]}').json() == reply
        return reply

    return api, post, course, uid


def ref(reply):
    a = reply["artifacts"][0]
    return dict(run_id=reply["run_id"], artifact_id=a["artifact_id"], version=a["version"])


def test_every_course_and_role(studio):
    api, post, _, _ = studio
    items = api.get("/api/v1/learning/samples").json()
    for item in items:
        m = item["material"]
        topic = m["topic"]
        params = dict(topic=topic, materials=[m])
        plan = post("coach", "plan", constraints=dict(scope=[topic], available_minutes=30),
                    learner_state={topic: "weak"})
        assert plan["artifacts"][0]["data"]["plan"]["items"][0]["topic"] == topic
        graph = post("knowledge", "map", **params)
        assert graph["result"]["evidence_refs"] == [f'{m["id"]}.p{m["page"]}']
        draft = post("author", "draft", **params)
        passed = post("inspector", "inspect", import_ref=ref(draft))
        assert passed["result"]["payload"]["verdict"] == "approve"
        assert "rubric" not in str(passed)
        grade = post("grader", "grade", import_ref=ref(passed), answer="A")
        assert grade["result"]["payload"]["verdict"] in ("correct", "wrong")
        check = post("verifier", "verify", claim=m["text"], **params)
        assert check["result"]["payload"]["verdict"] == "support"


def test_import_replay_and_trace(studio):
    api, post, course, uid = studio
    m = api.get("/api/v1/learning/samples").json()[0]["material"]
    draft = post("author", "draft", topic=m["topic"], materials=[m])
    original = ImportRef(**ref(draft))

    async def check():
        async with session_scope() as db:
            item = await read_artifact(user_id=uid, course_id=course, ref=original, db=db)
        case = await load_scenario("c3")
        ctx = scenario_context(PracticeClient(), case, imported=item)
        body = ScenarioCreate(case_id="c3", mode="review", goal=case.goal,
                              constraints=case.constraints, imports=[original])
        session = await scenario.create(course, uid, body, ctx, case.learner_state,
                                        artifact=original.model_dump(exclude={"run_id"}),
                                        stem=item.data["stem"])
        sid = session.session_id
        event = Message(request_id="start", kind="message", content="开始")
        await scenario.submit(sid, uid, event, ctx)
        await scenario.drive(sid, uid, ctx, apply_scenario_result)
        async with session_scope() as db:
            row = await db.get(ConsultationSessionRow, sid)
            assert row.status == "waiting"
            assert row.initial_snapshot["imports"] == [original.model_dump()]
            record, = await history(db, sid)
            result = RoleResult.model_validate(record.result["receipt"])
            assert (await apply_scenario_result(result, row, db)).model_dump() == record.change
            assert len(await history(db, sid)) == 1
            return sid, record.task_id

    sid, task = asyncio.run(check())
    path = f"/api/v1/consultations/{sid}/trace/{task}"
    assert api.get(path).json()["source_refs"] == []
    token = api.post("/api/v1/auth/login", json={"code": "dev-other"}).json()["access_token"]
    api.headers["Authorization"] = "Bearer " + token
    assert api.get(path).status_code == 404
    assert api.get(f"/api/v1/courses/{course}/agents/runs/{original.run_id}").status_code == 404


def test_additive_sqlite_upgrade(tmp_path):
    async def check():
        db = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'old.sqlite3'}")
        try:
            async with db.begin() as conn:
                new = [EducationRecord.__table__, ExpertRun.__table__]
                await conn.run_sync(lambda c: Base.metadata.create_all(
                    c, tables=[t for t in Base.metadata.sorted_tables if t not in new]))
                await conn.exec_driver_sql("insert into courses (id,title) values ('legacy','C4')")
                for _ in range(2):
                    await conn.run_sync(Base.metadata.create_all)
                names = await conn.run_sync(lambda c: inspect(c).get_table_names())
                assert all(t.name in names for t in new)
                old = await conn.exec_driver_sql("select title from courses where id='legacy'")
                assert old.scalar_one() == "C4"
        finally:
            await db.dispose()
    asyncio.run(check())
