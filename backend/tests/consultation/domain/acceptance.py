"""Run the isolated preview against a disposable in-memory database."""
import json
import os
from pathlib import Path

os.environ.update(DATABASE_URL="sqlite+aiosqlite:///:memory:", AUTH_DEV_LOGIN="true",
                  INIT_MEDIA_BUCKET="false", CONSULTATION_MODE="demo")

from fastapi.testclient import TestClient
from .preview import app


def collect(api):
    login = api.post("/api/v1/auth/login", json={"code": "dev-b2-acceptance"})
    login.raise_for_status()
    api.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    course = api.post("/api/v1/courses", json={"title": "合成练习"}).json()["id"]
    sample = next(s for s in api.get("/api/v1/learning/samples").json()
                  if s["material"]["topic"] == "queue")
    material = sample["material"]
    cases = []
    reference = None
    for role, action, extra, expected in [
        ("coach", "plan", dict(learner_state={"queue": "weak"},
                               constraints=dict(available_minutes=30, scope=["queue"])), None),
        ("knowledge", "map", {}, None), ("author", "draft", {}, None),
        ("inspector", "inspect", {}, "approve"), ("grader", "grade", dict(answer="B"), "correct"),
        ("verifier", "verify", dict(claim="普通队列从队尾插入"), "support"),
    ]:
        params = dict(topic="queue", materials=[material], **extra)
        if action in ("inspect", "grade"):
            params["import_ref"] = reference
        body = dict(request_id=role, refs=[material["id"]], input=dict(action=action, params=params))
        response = api.post(f"/api/v1/courses/{course}/agents/{role}/runs", json=body)
        response.raise_for_status()
        data = response.json()
        artifact, = data["artifacts"]
        reference = dict(run_id=data["run_id"], artifact_id=artifact["artifact_id"],
                         version=artifact["version"])
        actual = data["result"]["payload"].get("verdict")
        passed = actual == expected and data["result"]["status"] == "ok"
        cases.append(dict(input=body, expected=dict(status="ok", verdict=expected),
                          actual=data, passed=passed, failure=None if passed else "unexpected receipt"))
    return cases


if __name__ == "__main__":
    with TestClient(app) as api:
        results = collect(api)
    path = Path(__file__).resolve().parents[4] / "experiments/runs/b2-preview.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
    print(path.name, [(r["input"]["request_id"], r["passed"]) for r in results])
    if not all(r["passed"] for r in results):
        raise SystemExit(1)
