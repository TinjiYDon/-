"""Run the paired consultation matrix against the local FastAPI application."""
import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "experiments" / "cases"
CASES_ORDER = ("c1", "c2", "c3", "c4")
STRATEGIES = ("dynamic", "round_robin")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def lines(path, records):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records),
                    encoding="utf-8")


def utc():
    return datetime.now(timezone.utc).isoformat()


class RunError(Exception):
    pass


class Session:
    def __init__(self, client):
        self.client = client
        self.path = ""
        self.events = []
        self.summary = {}
        self.actions = []

    def request(self, method, path, body=None):
        response = self.client.request(method, "/api/v1" + path, json=body)
        if not response.is_success:
            raise RunError(f"{method} {path} returned HTTP {response.status_code}")
        return response.json()

    def snapshot(self):
        batch = self.request("GET", self.path + f"/events?after={len(self.events)}")
        expected = list(range(len(self.events) + 1, len(self.events) + len(batch) + 1))
        if [event["seq"] for event in batch] != expected:
            raise RunError("Missing or duplicate event sequence")
        self.events.extend(batch)
        self.summary = self.request("GET", self.path + "/summary")

    def send(self, kind, trigger=None, **fields):
        body = {"request_id": f"script-{len(self.actions)+1}", "kind": kind, **fields}
        action = {"trigger_seq": trigger, "request": body}
        self.actions.append(action)
        action["accepted"] = self.request("POST", self.path + "/events", body)
        self.snapshot()

    def approved(self):
        for event in reversed(self.events):
            if (event["kind"] == "receipt" and event["payload"].get("verdict") == "approve"
                    and event["payload"].get("artifact")):
                return event
        raise RunError("Script did not find a released question")


def execute(session, case, scenario, criteria, create_body, artifacts):
    from app.schemas.consultation.domain.experts import Question

    login = session.request("POST", "/auth/login", {"code": f"dev-eval-{uuid4().hex}"})
    session.client.headers["Authorization"] = "Bearer " + login["access_token"]
    course = session.request("POST", "/courses", {"title": "Synthetic evaluation"})["id"]
    created = session.request("POST", f"/courses/{course}/consultations", create_body)
    artifacts["created"] = created
    session.path = "/consultations/" + created["session_id"]
    session.snapshot()
    if case == "c4":
        artifacts["runtime_input"] = created["initial_state"]
        session.send("challenge", content=criteria["challenge"])
        if session.summary["status"] != "completed":
            raise RunError("C4 did not reach completed review")
        return "review_completed"
    plan = next(e for e in session.events if e["kind"] == "plan")
    if case == "c2":
        event = scenario["script"][0]["event"]
        session.send(event["kind"], plan["seq"], content=event["content"], payload=event["payload"])
    else:
        session.send("resume", plan["seq"])
    if case in ("c2", "c3"):
        if session.summary["status"] != "waiting":
            raise RunError("Expected waiting for the first released question")
        released = session.approved()
        if case == "c3" and released["payload"]["artifact"]["version"] <= 1:
            raise RunError("C3 failed to release a revised version")
        return "released_question_snapshot"
    questions = {item["artifact_id"]: item for item in scenario["artifacts"]}
    for step in scenario["script"]:
        if session.summary["status"] != "waiting":
            raise RunError("C1 did not reach the scripted answer point")
        released = session.approved()
        payload = released["payload"]
        expected = Question.model_validate(questions[step["artifact_id"]]["data"])
        if payload["stem"] != expected.public_stem():
            raise RunError("C1 released question does not match the frozen options")
        if released["seq"] <= (session.actions[-1]["trigger_seq"] or 0):
            raise RunError("C1 tried to reuse a release event")
        session.send("answer", released["seq"], content=step["content"], payload=payload["artifact"])
    if session.summary["status"] != "completed":
        raise RunError("C1 did not reach completed review")
    return "script_completed"


async def domain_records(sid):
    from app.db import session_scope
    from app.services.consultation.domain.progress import history

    async with session_scope() as db:
        return [{"task_id": row.task_id, "result": row.result, "change": row.change}
                for row in await history(db, sid)]


async def effective_attempts(sid):
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.consultation_learning import Grade, LearningState

    async with session_scope() as db:
        statement = select(Grade).join(
            LearningState,
            (LearningState.session_id == Grade.session_id)
            & (LearningState.active_grade_id == Grade.grade_id),
        ).where(LearningState.session_id == sid)
        return [{"attempt_id": row.data["attempt_id"], "grade_id": row.grade_id}
                for row in await db.scalars(statement)]


def pin_c1_questions():
    """Use identical authored candidates for both strategies in this isolated app."""
    from app.services.consultation.runtime import integrated

    bind_context = integrated.scenario_context

    def context_for_case(model, case, **kwargs):
        context = bind_context(model, case, **kwargs)
        if case.case_id != "c1":
            return context
        author = context.handlers["author"]
        candidates = integrated.LessonDemo([item.data for item in case.artifacts], {})

        async def select_candidate(task, ctx):
            if task.input["action"] != "draft":
                return await author(task, ctx)
            client = ctx.model_client
            ctx.model_client = candidates
            try:
                result = await author(task, ctx)
            finally:
                ctx.model_client = client
            result.usage_refs = []
            result.payload["details"]["source"] = "fixed_candidate"
            return result

        context.handlers["author"] = select_candidate
        return context

    integrated.scenario_context = context_for_case


def usage_records(events):
    rows = []
    seen = set()
    attempts = {}
    for event in events:
        if event["kind"] != "model_call":
            continue
        row = dict(event["payload"])
        identity = row["usage_id"]
        if identity in seen:
            raise RunError("Repeated usage_id")
        seen.add(identity)
        task = row["task_id"]
        attempts[task] = attempts.get(task, 0) + 1
        rows.append(dict(row, call_index_in_task=attempts[task], event_seq=event["seq"]))
    return rows


def count(rows, key):
    values = [row.get(key) for row in rows]
    return {"known": sum(value for value in values if value is not None),
            "unknown_calls": values.count(None)}


def run(client, target, case, strategy, repeat, commit, phase, model):
    scenario = read(CASES / case / ("base.json" if case == "c4" else "case.json"))
    criteria = read(CASES / case / "expected.json")
    body = {"case_id": case, "mode": "review", "strategy": strategy,
            "goal": scenario.get("goal", "复核 p 值判分")}
    if case == "c4":
        body["variant"] = "overturn"
    else:
        body["constraints"] = scenario["constraints"]
    run_id = uuid4().hex
    path = target / case / strategy / run_id
    path.mkdir(parents=True)
    session = Session(client)
    artifacts = {"education_records": []}
    manifest = dict(schema_version=1, run_id=run_id, pair_id=f"{case}-{repeat}", repeat=repeat,
                    case_id=case, strategy=strategy, phase=phase, commit=commit, started_at=utc(), model=model,
                    files={name: name for name in (
                        "input.json", "criteria.json", "events.jsonl", "usage.jsonl",
                        "artifacts.json", "summary.json", "interventions.json")})
    from app.services.consultation.runtime import scheduler

    write(path / "input.json", {"case": scenario, "create": body, "budget": {
        "dispatches": scheduler.MAX_DISPATCH, "model_calls": scheduler.MAX_CALLS,
        "tokens": scheduler.MAX_TOKENS,
    }})
    write(path / "criteria.json", criteria)
    outcome, reason = "recorded", None
    usage = []
    try:
        reason = execute(session, case, scenario, criteria, body, artifacts)
    except (RunError, KeyError, ValueError, StopIteration) as exc:
        outcome, reason = "failed", str(exc) if isinstance(exc, RunError) else type(exc).__name__
    try:
        if session.path:
            artifacts["education_records"] = client.portal.call(
                domain_records, artifacts["created"]["session_id"])
            if case == "c4" and phase != "demo":
                sid = artifacts["created"]["session_id"]
                artifacts["effective_attempts"] = client.portal.call(effective_attempts, sid)
        usage = usage_records(session.events)
    except (RunError, KeyError, ValueError) as exc:
        outcome, reason = "failed", str(exc) if isinstance(exc, RunError) else type(exc).__name__
    manifest.update(ended_at=utc(), status=outcome, stop_reason=reason,
                    model_calls=sum(row["source"] == "model" for row in usage))
    actual = [row for row in usage if row["source"] == "model"]
    manifest.update(input_tokens=count(actual, "input_tokens"),
                    output_tokens=count(actual, "output_tokens"))
    lines(path / "events.jsonl", session.events)
    lines(path / "usage.jsonl", usage)
    write(path / "artifacts.json", artifacts)
    write(path / "summary.json", session.summary)
    write(path / "interventions.json", session.actions)
    write(path / "manifest.json", manifest)
    print(case, strategy, outcome, reason, flush=True)
    return {key: manifest[key] for key in ("case_id", "strategy", "pair_id", "run_id", "status",
                                           "stop_reason", "model_calls")} | {
                                               "record_path": path.relative_to(target).as_posix()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=(*CASES_ORDER, "all"), default="all")
    parser.add_argument("--strategy", choices=(*STRATEGIES, "both"), default="both")
    parser.add_argument("--phase", choices=("demo", "pilot", "formal"), default="demo")
    args = parser.parse_args()
    if args.phase == "formal" and subprocess.run(
        ["git", "diff", "--quiet", "HEAD", "--"], cwd=ROOT, check=False
    ).returncode:
        parser.error("Commit the frozen configuration before running a formal batch")
    model = None
    if args.phase != "demo":
        key = os.environ.get("ECNU_CHAT_API_KEY", "").strip()
        if not key:
            parser.error("ECNU_CHAT_API_KEY is required for model evaluation")
        model = {"name": "ecnu-max", "endpoint": "https://chat.ecnu.edu.cn/open/api/v1/chat/completions",
                 "timeout_seconds": 45, "max_output_tokens": 1024,
                 "c1_author": "fixed_candidate"}
        os.environ.update(CONSULTATION_MODEL_URL=model["endpoint"],
                          CONSULTATION_MODEL_NAME=model["name"],
                          CONSULTATION_MODEL_TIMEOUT=str(model["timeout_seconds"]),
                          CONSULTATION_MODEL_API_KEY=key)
    target = ROOT / "experiments" / "runs" / f"a3-{args.phase}-{uuid4().hex[:12]}"
    target.mkdir(parents=True)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    sys.path.insert(0, str(ROOT / "backend"))
    from fastapi.testclient import TestClient

    with TemporaryDirectory(prefix="a3-db-", dir=target) as temp:
        database = (Path(temp) / "isolated.sqlite3").as_posix()
        os.environ.update(DATABASE_URL=f"sqlite+aiosqlite:///{database}", CONSULTATION_MODE="model" if model else "demo",
                          AUTH_DEV_LOGIN="true", INIT_MEDIA_BUCKET="false", API_V1_PREFIX="/api/v1")
        from app.main import app
        from app import db

        if model:
            pin_c1_questions()
        results = []
        with TestClient(app, raise_server_exceptions=False) as client:
            cases = CASES_ORDER if args.case == "all" else (args.case,)
            for index, case in enumerate(cases):
                strategies = STRATEGIES[::(-1 if index % 2 else 1)]
                if args.strategy != "both":
                    strategies = (args.strategy,)
                for strategy in strategies:
                    results.append(run(client, target, case, strategy, 1, commit, args.phase, model))
            if db.engine is not None:
                client.portal.call(db.engine.dispose)
    with (target / "index.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    print(target.relative_to(ROOT).as_posix())
    return int(any(row["status"] == "failed" for row in results))


if __name__ == "__main__":
    sys.exit(main())
