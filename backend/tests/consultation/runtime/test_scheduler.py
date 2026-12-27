import asyncio
from uuid import uuid4

import pytest

from app.api.v1.endpoints import consultations
from app.schemas.consultation.contracts import ModelRequest, ModelResponse
from app.schemas.consultation.phase2_http import ScenarioCreate, Message, ChangeConstraints
from app.services.consultation.runtime import scenario, scheduler, sessions, scenario_demo
from app.services.consultation.runtime.testing import FakeModelClient

CASE = dict(case_id="c1", mode="review", goal="假设检验",
            constraints=dict(scope=["p_value", "errors"], available_minutes=60))
PATCH = dict(scope=["p_value"], available_minutes=30, exam_date="2026-12-28")


@pytest.fixture(autouse=True)
def demo(monkeypatch):
    monkeypatch.setattr(consultations.settings, "consultation_mode", "demo")


def create(client, **values):
    course = client.post("/api/v1/courses", json={"title": "A2"}).json()
    res = client.post(f"/api/v1/courses/{course['id']}/consultations", json={**CASE, **values})
    assert res.status_code == 201, res.text
    return "/api/v1/consultations/" + res.json()["session_id"]


def send(client, path, kind="resume", content="继续", **values):
    return client.post(path + "/events", json={**dict(kind=kind, content=content,
                                                       request_id=uuid4().hex), **values})


def events(client, path):
    return client.get(path + "/events").json()


def summary(client, path):
    return client.get(path + "/summary").json()


@pytest.mark.parametrize("strategy", ["dynamic", "round_robin"])
def test_review_loop(client, strategy):
    path = create(client, strategy=strategy, constraints=dict(scope=["p_value"], available_minutes=60))
    assert send(client, path, "direct", payload="grader").status_code == 409
    assert send(client, path).status_code == 202
    log = events(client, path)
    assert summary(client, path)["status"] == "waiting"
    assert any(e["kind"] == "noop" for e in log) == (strategy == "round_robin")
    question = log[-1]["payload"]["artifact"]
    assert send(client, path, "answer", "B", payload=question).status_code == 202
    log = events(client, path)
    assert [e["author"] for e in log if e["kind"] == "receipt"] == [
        "knowledge", "author", "inspector", "grader", "verifier", "author", "inspector"]
    assert send(client, path, "answer", "A", payload=question).status_code == 409
    assert send(client, path, "answer", "B", payload=log[-1]["payload"]["artifact"]).is_success
    assert summary(client, path)["stop_reason"] == "目标达成"
    assert send(client, path).status_code == 409


def test_change_pause_and_owner(client):
    path = create(client, case_id="c2")
    assert send(client, path, "pause").is_success
    for _ in range(2):
        assert send(client, path, "change_constraints", payload=PATCH, request_id="once").json()["seq"] == 3
    data = summary(client, path)
    assert data["status"] == "paused"
    assert data["plan"]["constraint_version"] == 2
    assert data["plan"]["cancelled_refs"] == ["study-errors"]
    assert data["plan"]["retained_refs"] == ["study-p_value"]
    assert send(client, path).is_success
    assert send(client, path, "finish").is_success
    assert summary(client, path)["stop_reason"] == "用户结束"
    token = client.post("/api/v1/auth/login", json={"code": "dev-other"}).json()["access_token"]
    client.headers["Authorization"] = "Bearer " + token
    assert client.get(path + "/summary").status_code == 404
    assert client.get(path + "/events").status_code == 404
    assert send(client, path).status_code == 404


def test_reject_revision_and_blind_review(client):
    path = create(client, case_id="c3", constraints=dict(scope=["p_value"], available_minutes=60))
    assert send(client, path).is_success
    log = events(client, path)
    receipts = [e for e in log if e["kind"] == "receipt"]
    assert [r["payload"]["verdict"] for r in receipts] == ["reject", None, "approve"]
    assert "C. 原假设为真" not in str(log)
    assert receipts[-1]["payload"]["artifact"]["version"] == 2
    assert send(client, path, "answer", "A", payload=receipts[-1]["payload"]["artifact"]).is_success
    assert summary(client, path)["status"] == "completed"


def test_blocked(client, monkeypatch):
    original = consultations.integrated.scenario_context

    async def missing(task, ctx):
        result = await scenario_demo.expert(task, ctx)
        result.status = "blocked"
        result.payload["verdict"] = "pending"
        return result

    def roles(*args, **kwargs):
        ctx = original(*args, **kwargs)
        ctx.handlers["inspector"] = missing
        return ctx

    monkeypatch.setattr(consultations.integrated, "scenario_context", roles)
    path = create(client, case_id="c2")
    send(client, path)
    assert summary(client, path)["status"] == "needs_review"
    assert "stem" not in str(events(client, path))


def test_stale_paid_result_is_not_applied(client):
    async def check():
        ctx = scenario_demo.demo_roles()
        ctx.model_client = FakeModelClient([ModelResponse(
            usage_id="u", output={}, input_tokens=8, output_tokens=3)])
        created = await scenario.create("course", "owner", ScenarioCreate(**CASE), ctx, {})
        sid = created.session_id
        applied = []

        async def delayed(task, context):
            if task.constraint_version == 1:
                await context.model_client.generate(ModelRequest(
                    role="author", task_id=task.task_id, prompt="test"))
                _, launch = await scenario.submit(sid, "owner", ChangeConstraints(
                    kind="change_constraints", content="缩短", request_id="r2", payload=PATCH), ctx)
                assert not launch
            return await scenario_demo.expert(task, context)

        async def apply(result, row, db):
            from app.schemas.consultation.phase2 import ScenarioChange
            applied.append(result.task_id)
            return ScenarioChange(artifact_refs=[], claim_refs=[])

        ctx.handlers["author"] = delayed
        await scenario.submit(sid, "owner", Message(kind="message", content="开始", request_id="r"), ctx)
        await scenario.drive(sid, "owner", ctx, apply)
        log = await sessions.list_events(sid, "owner", 0)
        stale, = [e for e in log if e.kind == "stale"]
        assert stale.payload["task_id"] not in applied
        state = await sessions.get_summary(sid, "owner")
        assert state.usage.calls == 1 and state.usage.input_tokens == 8
        assert state.status == "waiting" and state.plan.constraint_version == 2

    asyncio.run(check())


def test_budget_and_progress_guards():
    state = dict(stage="start", idle=0, dispatches=0, calls=0, tokens=0)
    for key, limit in (("dispatches", 8), ("calls", 24), ("tokens", 60000), ("idle", 2)):
        assert scheduler.stop_reason({**state, key: limit})
        assert not scheduler.stop_reason({**state, key: limit - 1})
    assert scheduler.stop_reason(dict(state, stage="rejected", repairs=2))


@pytest.mark.parametrize("strategy,first", [("dynamic", "author"), ("round_robin", "knowledge")])
def test_same_time_limit_different_first_action(client, strategy, first):
    path = create(client, case_id="c2", strategy=strategy)
    send(client, path, "change_constraints", payload=PATCH)
    decisions = [e for e in events(client, path) if e["kind"] == "decision"]
    assert decisions[0]["payload"]["role"] == first
    assert decisions[0]["payload"]["candidates"] == ["map", "draft"]


def test_c4_fixed_order(client):
    course = client.post("/api/v1/courses", json={"title": "fixed"}).json()
    res = client.post(f"/api/v1/courses/{course['id']}/consultations", json=dict(
        case_id="c4", variant="overturn", strategy="round_robin", mode="review", goal="R1"))
    path = "/api/v1/consultations/" + res.json()["session_id"]
    send(client, path, "challenge", "R1")
    assert [e["author"] for e in events(client, path) if e["kind"] in ("noop", "receipt")] == list(scheduler.ORDER)
    assert summary(client, path)["verdict"] == "overturn"


def test_direct_and_retry(client, monkeypatch):
    original = consultations.integrated.scenario_context
    attempts = []

    async def flaky(task, ctx):
        attempts.append(task.task_id)
        if len(attempts) == 1:
            raise TimeoutError
        return await author(task, ctx)

    author = None

    def roles(*args, **kwargs):
        nonlocal author
        ctx = original(*args, **kwargs)
        author = ctx.handlers["author"]
        ctx.handlers["author"] = flaky
        return ctx

    monkeypatch.setattr(consultations.integrated, "scenario_context", roles)
    path = create(client, case_id="c2")
    send(client, path, "direct", "直接出题", payload="author")
    first = next(e for e in events(client, path) if e["kind"] == "receipt")
    assert first["author"] == "author" and first["payload"]["retries"] == 1
    assert len(attempts) == 2 and attempts[0] == attempts[1]


def test_independent_coach():
    from app.schemas.consultation.contracts import RoleTask
    from app.services.consultation.runtime.roles import run_role

    for state, topic in (("mastered", "errors"), ("weak", "p_value")):
        task = RoleTask(task_id="coach", session_id="isolated", constraint_version=1,
                        refs=["profile"], input=dict(action="plan", params=dict(
                            constraints=CASE["constraints"], rejected_refs=["q"],
                            learner_state={"p_value": state, "errors": "consolidating"})))
        result = asyncio.run(run_role("coach", task, scenario_demo.demo_roles()))
        assert result.payload["details"]["plan"]["items"][0]["topic"] == topic
        assert "剔除" in result.message and result.evidence_refs == ["profile"]


def test_model_and_import_do_not_fall_back(client, monkeypatch):
    course = client.post("/api/v1/courses", json={"title": "import"}).json()
    url = f"/api/v1/courses/{course['id']}/consultations"
    res = client.post(url, json=dict(CASE, imports=[dict(run_id="u", artifact_id="q", version=1)]))
    assert res.status_code == 404
    monkeypatch.setattr(consultations.settings, "consultation_mode", "model")
    monkeypatch.setattr(consultations.settings, "consultation_model_url", "")
    assert client.post(url, json=CASE).status_code == 503


def test_meter_blocks_before_call_and_caps_output():
    client = FakeModelClient([ModelResponse(usage_id="test", output={})])
    meter = scenario.Meter(client, {"calls": 23, "tokens": 0, "source": "model"})
    req = ModelRequest(role="author", task_id="t", prompt="test")
    asyncio.run(meter.generate(req))
    assert client.requests[0].max_tokens == 1024
    with pytest.raises(scenario.BudgetExceeded):
        asyncio.run(meter.generate(req))
    meter = scenario.Meter(client, {"calls": 0, "tokens": 59000, "source": "model"})
    with pytest.raises(scenario.BudgetExceeded):
        asyncio.run(meter.generate(req))
    assert len(client.requests) == 1
