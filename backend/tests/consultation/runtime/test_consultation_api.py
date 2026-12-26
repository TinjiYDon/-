import asyncio

import pytest

from app import db
from app.api.v1.endpoints import consultations
from app.schemas.consultation.contracts import ModelRequest, ModelResponse
from app.schemas.consultation.session import ConsultationChallenge, ConsultationCreate
from app.services.consultation.runtime import sessions
from app.services.consultation.runtime.c4_demo import load_demo_case
from app.services.consultation.runtime.testing import FakeModelClient


@pytest.fixture(autouse=True)
def demo_mode(monkeypatch):
    monkeypatch.setattr(consultations.settings, "consultation_mode", "demo")


CASE = {"case_id": "c4", "variant": "overturn", "mode": "review", "goal": "Check R1"}
CHALLENGE = {"request_id": "req-1", "kind": "challenge", "content": "Read my answer again"}


def create_consultation(client, variant="overturn"):
    course = client.post("/api/v1/courses", json={"title": "C4"}).json()
    path = f"/api/v1/courses/{course['id']}/consultations"
    response = client.post(path, json={**CASE, "variant": variant})
    assert response.status_code == 201
    return response.json()


@pytest.mark.parametrize(("variant", "status", "roles", "pvalue", "active_grade", "withdrawn"), [
    ("overturn", "completed", ["inspector", "grader"], "consolidating", "grade_02",
     ["grade_01", "mis_01"]),
    ("uphold", "completed", ["inspector"], "weak", "grade_01", []),
    ("pending", "needs_review", ["inspector"], "needs_review", None, []),
])
def test_create_accept_and_read_consultation(
    client, variant, status, roles, pvalue, active_grade, withdrawn
):
    created = create_consultation(client, variant)
    assert created["initial_state"]["initial_grade"]["source"] == "demo_preset"
    path = f"/api/v1/consultations/{created['session_id']}"

    response = client.post(f"{path}/events", json=CHALLENGE)
    assert response.status_code == 202
    assert response.json()["seq"] == 1
    retry = client.post(f"{path}/events", json={**CHALLENGE, "content": "Different text"})
    assert retry.status_code == 202
    assert retry.json() == response.json()
    second = client.post(f"{path}/events", json={**CHALLENGE, "request_id": "req-2"})
    assert second.status_code == 409

    events = client.get(f"{path}/events").json()
    assert [item["seq"] for item in events] == list(range(1, len(events) + 1))
    assert events[0]["content"] == CHALLENGE["content"]
    assert [event["author"] for event in events if event["kind"] == "receipt"] == roles
    assert all(event["refs"] for event in events[1:])
    assert events[2]["payload"]["active_grade_id"] is None
    assert events[2]["payload"]["after"]["pvalue"] == "needs_review"
    assert events[3]["payload"]["payload"]["source"] == "demo"
    assert client.get(f"{path}/events?after=1").json() == events[1:]
    assert client.get(f"{path}/events?after={len(events)}").json() == []
    assert client.get(f"{path}/events?after=-1").status_code == 422
    summary = client.get(f"{path}/summary").json()
    assert summary["status"] == status
    assert summary["verdict"] == variant
    assert summary["initial_state"] == created["initial_state"]
    assert summary["state_change"]["active_grade_id"] == active_grade
    assert summary["state_change"]["withdrawn_ids"] == withdrawn
    assert summary["state_change"]["after"]["pvalue"] == pvalue
    assert summary["state_change"]["after"]["significance_level"] == "mastered"
    assert bool(summary["unresolved"]) == (variant == "pending")


def test_role_failure_is_visible_without_reporting_a_verdict(client, monkeypatch):
    make_demo_context = consultations.demo_context

    async def fail(_task, _context):
        raise TimeoutError("Demo inspector failed")

    def failing_context():
        context = make_demo_context()
        context.handlers["inspector"] = fail
        return context

    monkeypatch.setattr(consultations, "demo_context", failing_context)
    created = create_consultation(client)
    path = f"/api/v1/consultations/{created['session_id']}"
    assert client.post(f"{path}/events", json=CHALLENGE).status_code == 202
    summary = client.get(f"{path}/summary").json()
    assert summary["status"] == "failed"
    assert summary["verdict"] is None
    assert summary["state_change"]["active_grade_id"] is None
    assert client.get(f"{path}/events").json()[-1]["kind"] == "error"


def test_model_configuration_does_not_fall_back_to_demo(client, monkeypatch):
    course = client.post("/api/v1/courses", json={"title": "C4"}).json()
    path = f"/api/v1/courses/{course['id']}/consultations"
    monkeypatch.setattr(consultations.settings, "consultation_mode", "model")
    monkeypatch.setattr(consultations.settings, "consultation_model_url", "")
    response = client.post(path, json=CASE)
    assert response.status_code == 503
    assert "模型请求地址" in response.json()["detail"]
    monkeypatch.setattr(consultations.settings, "consultation_model_url", "https://model.invalid/chat")
    monkeypatch.setattr(consultations.settings, "consultation_model_name", "example-model")
    response = client.post(path, json=CASE)
    assert response.status_code == 201
    assert response.json()["initial_state"]["execution_mode"] == "model"
    assert response.json()["initial_state"]["question"]["qa_status"] == "approved"


@pytest.mark.parametrize("fail", [False, True])
def test_model_calls_are_recorded_in_events(client, monkeypatch, fail):
    make_demo_context = consultations.demo_context
    model = FakeModelClient([] if fail else [
        ModelResponse(usage_id="call-1", output={}, input_tokens=11),
        ModelResponse(usage_id="call-2", output={}, output_tokens=7),
    ])

    def instrumented_context():
        context = make_demo_context()
        context.model_client = model
        inspect = context.handlers["inspector"]

        async def inspect_with_model(task, ctx):
            replies = []
            for prompt in ("Sample blind prompt", "Sample comparison prompt"):
                replies.append(await ctx.model_client.generate(ModelRequest(
                    role="inspector", task_id=task.task_id, prompt=prompt
                )))
            receipt = await inspect(task, ctx)
            receipt.usage_refs = [reply.usage_id for reply in replies]
            return receipt

        context.handlers["inspector"] = inspect_with_model
        return context

    monkeypatch.setattr(consultations, "demo_context", instrumented_context)
    created = create_consultation(client)
    path = f"/api/v1/consultations/{created['session_id']}"
    assert client.post(f"{path}/events", json=CHALLENGE).status_code == 202
    events = client.get(f"{path}/events").json()
    records = [event["payload"] for event in events if event["kind"] == "model_call"]
    assert all(record["source"] == "demo" and record["elapsed_ms"] >= 0 for record in records)
    assert "Sample blind prompt" not in str(events)
    if fail:
        assert len(records) == 1
        assert records[0]["error"] == "client_error"
        assert records[0]["input_tokens"] is None
        assert events[-1]["kind"] == "error"
    else:
        assert [(r["usage_id"], r["input_tokens"], r["output_tokens"]) for r in records] == [
            ("call-1", 11, None), ("call-2", None, 7),
        ]
        receipt = next(event for event in events if event["author"] == "inspector"
                       and event["kind"] == "receipt")
        assert receipt["payload"]["usage_refs"] == ["call-1", "call-2"]
        assert {r["task_id"] for r in records} == {receipt["payload"]["task_id"]}


def test_consultation_requires_owner(client, monkeypatch):
    created = create_consultation(client)
    path = f"/api/v1/consultations/{created['session_id']}"
    response = client.post("/api/v1/auth/login", json={"code": "dev-other-consultation"})
    client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
    assert client.get(f"{path}/events").status_code == 404
    assert client.get(f"{path}/summary").status_code == 404
    assert client.post(f"{path}/events", json=CHALLENGE).status_code == 404

    del client.headers["Authorization"]
    from app.api import deps

    monkeypatch.setattr(deps.settings, "auth_required", False)
    assert client.get(f"{path}/events").status_code == 401
    assert client.get(f"{path}/summary").status_code == 401
    assert client.post(f"{path}/events", json=CHALLENGE).status_code == 401
    assert client.post("/api/v1/courses/missing/consultations", json=CASE).status_code == 401


def test_missing_course_and_invalid_variant(client):
    path = "/api/v1/courses/missing/consultations"
    assert client.post(path, json=CASE).status_code == 404
    assert client.post(path, json={**CASE, "variant": "unknown"}).status_code == 422


def test_concurrent_requests_and_database_reopen(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "engine", db.engine)
    monkeypatch.setattr(db, "SessionLocal", db.SessionLocal)
    url = f"sqlite+aiosqlite:///{(tmp_path / 'consultations.sqlite3').as_posix()}"

    async def check():
        engine = db.configure_engine(url)
        try:
            await db.init_db()
            created = await sessions.create_session(
                "course", "owner", ConsultationCreate.model_validate(CASE), load_demo_case("overturn")
            )
            request = ConsultationChallenge.model_validate(CHALLENGE)
            session_id = created.session_id
            first, retry = await asyncio.gather(
                sessions.append_challenge(session_id, "owner", request),
                sessions.append_challenge(session_id, "owner", request),
            )
            assert first.receipt == retry.receipt
            assert first.receipt.seq == 1
            assert first.is_new != retry.is_new
        finally:
            await engine.dispose()
        engine = db.configure_engine(url)
        try:
            events = await sessions.list_events(session_id, "owner", 0)
            assert [event.seq for event in events] == [1]
            summary = await sessions.get_summary(session_id, "owner")
            assert summary.initial_state == created.initial_state
        finally:
            await engine.dispose()

    asyncio.run(check())
