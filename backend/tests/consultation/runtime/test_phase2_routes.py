"""Exercise the mounted application, not the preview router."""
from uuid import uuid4

import pytest

from app.core.config import settings


@pytest.fixture
def course(client, monkeypatch):
    monkeypatch.setattr(settings, "consultation_mode", "demo")
    return client.post("/api/v1/courses", json={"title": "integration"}).json()["id"]


def draft(client, course, index=0):
    material = client.get("/api/v1/learning/samples").json()[index]["material"]
    result = client.post(f"/api/v1/courses/{course}/agents/author/runs", json={
        "request_id": uuid4().hex, "refs": [material["id"]],
        "input": {"action": "draft", "params": {"topic": material["topic"], "materials": [material]}}
    }).json()
    item, = result["artifacts"]
    assert "answer" not in item["data"]
    return dict(run_id=result["run_id"], artifact_id=item["artifact_id"], version=item["version"])


def create(client, course, imports, case="c1"):
    return client.post(f"/api/v1/courses/{course}/consultations", json=dict(
        case_id=case, goal="复习", mode="review", imports=imports,
        constraints=dict(scope=["p_value"], available_minutes=60)))


def test_import_scope(client, course):
    item = draft(client, course)
    assert create(client, course, [dict(item, version=2)]).status_code == 404
    assert create(client, course, [item, item]).status_code == 422
    assert create(client, course, [draft(client, course, 1)]).status_code == 422
    other = client.post("/api/v1/courses", json={"title": "other"}).json()["id"]
    assert create(client, other, [item]).status_code == 404
    token = client.post("/api/v1/auth/login", json={"code": "dev-other"}).json()["access_token"]
    client.headers["Authorization"] = "Bearer " + token
    assert create(client, course, [item]).status_code == 404


@pytest.mark.parametrize("case", ["c1", "c3"])
def test_inspection_refs_hidden_until_answer(client, course, case):
    imports = [draft(client, course)] if case == "c1" else []
    created = create(client, course, imports, case).json()
    assert created["initial_state"]["imports"] == imports
    path = "/api/v1/consultations/" + created["session_id"]
    assert client.post(path+"/events", json=dict(request_id="r", kind="resume")).is_success
    log = client.get(path+"/events").json()
    summary = client.get(path+"/summary").json()
    assert summary["status"] == "waiting" and summary["usage"]["calls"] == 0
    receipts = [e for e in log if e["kind"] == "receipt"]
    artifact = receipts[-1]["payload"]["artifact"]
    assert artifact["version"] == (2 if case == "c3" else 1)
    for version in range(1, artifact["version"]+1):
        assert f"{artifact['artifact_id']}.v{version}." not in str([log, summary])
    trace = path + "/trace/event:" + str(receipts[0]["seq"])
    assert client.get(trace).json()["source_refs"] == []
    assert client.post(path+"/events", json=dict(
        request_id="a", kind="answer", content="A", payload=artifact)).is_success
    assert client.get(path+"/summary").json()["status"] == "completed"
    detail = client.get(trace).json()
    assert detail["source_refs"]
    if case == "c3":
        assert detail["status"] == "rejected" and "A、C" in detail["claim"]


def test_shared_budget_c4(client, course, monkeypatch):
    from app.services.consultation.runtime import scheduler
    from app.api.v1.endpoints import consultations
    from app.services.consultation.runtime.testing import FakeModelClient

    model = FakeModelClient([])
    monkeypatch.setattr(consultations, "configured_model", lambda: model)
    monkeypatch.setattr(scheduler, "MAX_CALLS", 0)
    data = dict(case_id="c4", variant="overturn", mode="review", goal="R1")
    created = client.post(f"/api/v1/courses/{course}/consultations", json=data).json()
    path = "/api/v1/consultations/" + created["session_id"]
    assert client.post(path+"/events", json=dict(kind="challenge", request_id="r", content="R1")).is_success
    assert not model.requests
    assert client.get(path+"/summary").json()["status"] == "needs_review"
    assert client.get(path+"/events").json()[-1]["payload"]["reason"] == "budget"
