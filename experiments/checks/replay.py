"""Disposable API replay. Run as a fresh process with the backend venv."""

import argparse
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch


def replay(api):
    from app.api.v1.endpoints import learning
    from app.db import session_scope
    from app.models.consultation_learning import ExpertRun

    def post(path, **body):
        response = api.post("/api/v1/" + path, json=body)
        response.raise_for_status()
        return response.json()

    async def stored(run_id):
        async with session_scope() as db:
            return (await db.get(ExpertRun, run_id)).response["result"]["payload"]["details"]

    token = post("auth/login", code="dev-b3-replay")["access_token"]
    api.headers["Authorization"] = "Bearer " + token
    course = "courses/" + post("courses", title="B3 合成复验")["id"]
    library = learning.samples()
    material = library[0]["material"]
    other = next(s["material"] for s in library if s["material"]["topic"] == "queue")
    records = []

    def run(role, action, condition, test, mat=material, source="demo", status="ok", **extra):
        params = dict(topic=mat["topic"], materials=[mat], **extra)
        body = dict(
            request_id=f"b3-{len(records)}", refs=[mat["id"]], input=dict(action=action, params=params)
        )
        path = f"{course}/agents/{role}/runs"
        data = post(path, **body)
        details = api.portal.call(stored, data["run_id"])
        result = data["result"]
        passed = bool(result["status"] == status and test(details, result["payload"].get("verdict")))
        records.append(
            dict(
                role=role,
                source=source,
                path=path,
                request=body,
                expected=condition,
                response=data,
                details=details,
                passed=passed,
                failure=None if passed else condition,
            )
        )
        if not data["artifacts"]:
            return None
        (item,) = data["artifacts"]
        return dict(run_id=data["run_id"], artifact_id=item["artifact_id"], version=item["version"])

    for state, first in [("weak", "p_value"), ("mastered", "errors")]:

        def plan(d, v):
            p = d["plan"]
            return (
                p["items"][0]["topic"] == first
                and sum(i["minutes"] for i in p["items"]) <= 30
                and "剔除" in p["reason"]
            )

        run(
            "coach",
            "plan",
            "30 分钟内剔除拒题，优先 " + first,
            plan,
            source="rule",
            rejected_refs=["bad.v1"],
            constraints=dict(available_minutes=30, scope=["p_value", "errors"]),
            learner_state=dict(p_value=state, errors="untested"),
        )
    for mat in (material, other):
        run(
            "knowledge",
            "map",
            "定义及摘录来自当前讲义",
            lambda d, v: mat["text"] in str(d) and d.get("locations"),
            mat=mat,
        )

    def draft(d, v):
        q = d["question"]
        return (
            q["status"] == "draft"
            and q["answer"] in q["options"]
            and q["rubric"]
            and set(q["explanations"]) == set(q["options"])
            and q["material_refs"]
        )

    refs = [
        run(
            "author",
            "draft",
            "草题有答案、逐项解释、细则、来源",
            draft,
            difficulty=level,
            mistake="混淆零假设",
        )
        for level in ("基础", "进阶")
    ]
    approved = run(
        "inspector",
        "inspect",
        "盲解和复核均选 A，放行",
        lambda d, v: v == "approve" and d["blind"]["choices"] == d["check"]["choices"] == ["A"],
        import_ref=refs[0],
    )
    # Change only the server-side answer key; PracticeClient still solves the original item.
    library[0]["question"]["answer"] = "B"
    with patch.object(learning, "samples", return_value=library):
        run(
            "inspector",
            "inspect",
            "错键 B，独立选 A，退回",
            lambda d, v: v == "reject"
            and d["blind"]["choices"] == ["A"]
            and d["check"]["choices"] == ["A"]
            and d["feedback"],
            sample="p_value",
            source="demo+错键注入",
        )
    for answer, hint, expected in [("A", False, "correct"), ("A", True, "correct"), ("B", False, "wrong")]:
        run(
            "grader",
            "grade",
            expected + " 保留提示标记及逐项分数",
            lambda d, v: v == expected
            and d["hint_used"] == hint
            and d["marks"]
            and d["score"] == int(answer == "A"),
            import_ref=approved,
            answer=answer,
            hint_used=hint,
        )
    for claim, expected in [("它不是零假设成立的概率", "support"), ("讲义给出样本量 100", "pending")]:
        run(
            "verifier",
            "verify",
            expected,
            lambda d, v: v == expected
            and (
                d["quote"] and d["quote"] in material["text"]
                if v == "support"
                else not d["quote"] and d["missing"]
            ),
            claim=claim,
            status="ok" if expected == "support" else "blocked",
        )

    def create(case, **extra):
        body = dict(case_id=case, goal="复习", mode="review", strategy="dynamic", **extra)
        created = post(course + "/consultations", **body)
        path = "consultations/" + created["session_id"]
        record = dict(request=body, created=created, actions=[])

        def send(kind, **fields):
            req = dict(kind=kind, request_id="replay-" + kind, **fields)
            record["actions"].append(dict(request=req, response=post(path + "/events", **req)))
            for key in ("events", "summary"):
                resp = api.get("/api/v1/" + path + "/" + key)
                resp.raise_for_status()
                record[key] = resp.json()

        return record, send

    trace, send = create("c1", imports=refs[:1], constraints=dict(scope=["p_value"], available_minutes=60))
    send("resume")
    release = trace["events"][-1]
    target = release["payload"]["artifact"]
    send("answer", content="A", payload=target)
    grade = next(e for e in trace["events"] if e["author"] == "grader" and e["kind"] == "receipt")
    trace["passed"] = (
        trace["created"]["initial_state"]["imports"] == refs[:1]
        and release["author"] == "inspector"
        and release["payload"]["verdict"] == "approve"
        and all(target[k] == refs[0][k] for k in target)
        and grade["payload"]["verdict"] == "correct"
        and trace["summary"]["status"] == "completed"
        and f"event:{grade['seq']}" in trace["summary"]["evidence_refs"]
    )
    variants = {}
    for variant in ("overturn", "uphold", "pending"):
        record, send = create("c4", variant=variant)
        send("challenge", content="我在第一句写了假设成立，请按 R1 复核")
        summary = record["summary"]
        record["passed"] = (
            summary.get("verdict") == variant
            and summary["state_change"]["active_grade_id"]
            == dict(overturn="grade_02", uphold="grade_01", pending=None)[variant]
        )
        variants[variant] = record
    roles = {r["role"]: all(x["passed"] for x in records if x["role"] == r["role"]) for r in records}
    return dict(standalone=records, roles=roles, provenance=trace, variants=variants)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, default=Path("experiments/runs/b3-replay.json"))
    args = parser.parse_args()
    os.environ.update(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AUTH_REQUIRED="true",
        AUTH_DEV_LOGIN="true",
        INIT_MEDIA_BUCKET="false",
        CONSULTATION_MODE="demo",
    )
    sys.path.insert(0, str(args.root.resolve() / "backend"))
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as api:
        result = replay(api)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    flags = [result["provenance"]["passed"]] + [v["passed"] for v in result["variants"].values()]
    print(result["roles"], flags)
    if not all(flags + list(result["roles"].values())):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
