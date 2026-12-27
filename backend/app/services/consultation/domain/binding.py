"""Attach trusted scenario data to A2 tasks without adding fields to public schemas."""
from copy import deepcopy

from app.db import session_scope
from app.schemas.consultation.phase2 import ArtifactRef
from app.services.consultation.runtime.roles import RoleContext
from app.services.consultation.runtime.scheduler import coach
from . import handlers
from .progress import history


EXPERTS = {name: getattr(handlers, name) for name in
           ("knowledge", "author", "inspector", "grader", "verifier")}


def initial_profile(case):
    """Preserve pre-existing work across plan changes without disclosing keys."""
    profile = deepcopy(case.learner_state)
    profile["prior_attempts"] = [a.model_dump() for a in case.artifacts if a.kind == "attempt"]
    return profile


def scenario_context(client, case, *, imported=None):
    """One context per run. Pass only artifacts already authorized by read_artifact."""
    ctx = RoleContext(client)
    ctx.register("coach", coach)

    def adapt(handler):
        async def call(task, context):
            bound = task.model_copy(deep=True)
            p = bound.input["params"]
            p["materials"] = deepcopy(case.materials)
            target = p.get("artifact")
            action = task.input["action"]
            if action == "draft":
                async with session_scope() as db:
                    rows = await history(db, task.session_id)
                for row in reversed(rows):
                    entry = row.result["entry"]
                    if entry["topic"] == p["topic"] and entry["action"] == "map":
                        p["concepts"] = row.result["receipt"]["payload"]["details"]["concepts"]
                        bound.refs.append(row.task_id)
                        break
            if target and action in ("inspect", "grade", "revise"):
                async with session_scope() as db:
                    rows = await history(db, task.session_id)
                for row in reversed(rows):
                    payload = row.result["receipt"]["payload"]
                    if payload["artifact"] == target and "question" in payload["details"]:
                        p["question"] = deepcopy(payload["details"]["question"])
                        if action == "revise":
                            p["feedback"] = payload["details"]["feedback"]
                        break
                else:
                    for item in ([imported] if imported else case.artifacts):
                        if (item.kind == "question" and
                                ArtifactRef(**target).model_dump() == item.model_dump(
                                    include={"artifact_id", "version"})):
                            p["question"] = deepcopy(item.data)
                            break
            if action == "grade":
                p["attempt_id"] = task.refs[-1] if task.refs else task.task_id
            result = await handler(bound, context)
            if action == "grade":
                result.payload["details"]["submitted_at"] = case.clock.isoformat()
            return result
        return call

    for role, handler in EXPERTS.items():
        ctx.register(role, adapt(handler))
    return ctx
