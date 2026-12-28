"""Exercise B2 alternate inputs against the actual scheduler using explicit fakes."""

import asyncio
import json
import os
from pathlib import Path
import sys


async def run():
    from app import db
    from app.services.consultation.domain.cases import CASES, load_scenario
    from app.services.consultation.domain.binding import scenario_context
    from app.schemas.consultation.phase2_http import ChangeConstraints
    from app.services.consultation.runtime import scenario
    from tests.consultation.domain.test_experts import (
        fake,
        MAP,
        DRAFT,
        BLIND,
        CHECK,
        mark,
        start,
        step,
        answer,
    )

    await db.init_db()
    rows = []
    for strategy in ("dynamic", "round_robin"):
        for key in ("c1", "c2", "c3"):
            case = await load_scenario(key)
            alt = json.loads((CASES.parent / key / "alternate.json").read_text("utf8"))
            event = None
            extra = {}
            if key == "c1":
                q = case.artifacts[0].data
                outputs = [
                    MAP,
                    dict(DRAFT, **{k: q[k] for k in ("stem", "options", "answer", "rubric")}),
                    BLIND,
                    CHECK,
                    mark(),
                ]
            elif key == "c2":
                outputs = ([MAP] if strategy == "round_robin" else []) + [DRAFT, BLIND, CHECK]
                event = ChangeConstraints.model_validate(alt["event"])
            else:
                case.artifacts[0] = type(case.artifacts[0]).model_validate(alt)
                extra = dict(
                    artifact=dict(artifact_id=alt["artifact_id"], version=1), stem=alt["data"]["stem"]
                )
                outputs = [BLIND, CHECK]
            model = fake(*outputs)
            ctx = scenario_context(model, case)
            sid = await start(case, ctx, strategy, **extra)
            row = await step(sid, ctx, event)
            if key == "c1":
                row = await step(sid, ctx, answer(row, alt["script"][0]["content"]))
                ok = row.status == "completed" and len(model.requests) == 5
            elif key == "c2":
                _, launch = await scenario.submit(sid, "owner", event, ctx)
                plan = row.summary["plan"]
                ok = (
                    not launch
                    and row.constraint_version == 2
                    and plan["constraints"]["scope"] == ["p_value", "errors"]
                    and sum(t["minutes"] for t in plan["items"]) == 15
                    and row.status == "waiting"
                )
            else:
                ok = (
                    row.status == "waiting"
                    and row.summary["artifact"] == extra["artifact"]
                    and len(model.requests) == 2
                )
            rows.append(
                dict(
                    case_id=key,
                    strategy=strategy,
                    source="FakeModelClient",
                    status=row.status,
                    requests=len(model.requests),
                    artifact=row.summary.get("artifact"),
                    plan=row.summary.get("plan"),
                    passed=ok,
                )
            )
    return rows


if __name__ == "__main__":
    os.environ.update(
        DATABASE_URL="sqlite+aiosqlite:///:memory:", CONSULTATION_MODE="demo", INIT_MEDIA_BUCKET="false"
    )
    sys.path.insert(0, str(Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve() / "backend"))
    rows = asyncio.run(run())
    path = Path("experiments/runs/b3-alternates.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print([(r["case_id"], r["strategy"], r["passed"]) for r in rows])
    if not all(r["passed"] for r in rows):
        raise SystemExit(1)
