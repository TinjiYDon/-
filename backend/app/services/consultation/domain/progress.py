"""Replay per-session education evidence. Never commit the caller's transaction."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consultation_learning import EducationRecord
from app.models.consultation_session import ConsultationSessionRow
from app.schemas.consultation.contracts import RoleResult, StateChange
from app.schemas.consultation.phase2 import ACTION_ROLE, ResultPayload, ScenarioChange


def rebuild(initial, entries, topic, withdrawn=()):
    """Entries in original submission order. Last grade for an attempt supersedes earlier ones."""
    state = deepcopy(initial)
    excluded = set(withdrawn)
    relevant = [e for e in entries if e["topic"] == topic and e["id"] not in excluded]
    # A replacement grade retains the submission's original chronological position.
    latest = {e["attempt_id"]: e for e in relevant if e["action"] == "grade"}
    seen = set()
    mistakes = state.setdefault("misconceptions", [])
    dates, grades = set(), []
    active = None
    for e in relevant:
        opened = [m for m in mistakes if m["kp_id"] == topic and
                  m["status"] in ("open", "explained", "verifying")]
        if e["action"] == "verify" and e.get("verdict") == "support":
            for m in opened:
                m.update(status="explained", corrected_by=e["id"])
        elif e["action"] == "inspect" and e.get("verdict") == "approve":
            for m in opened:
                if m["status"] == "explained":
                    m.update(status="verifying", practice=e["artifact"])
        elif e["action"] == "grade":
            if e["attempt_id"] in seen:
                continue
            seen.add(e["attempt_id"])
            e = latest[e["attempt_id"]]
            active = e["id"]
            grades.append(active)
            day = date.fromisoformat(e["day"])
            correct = e["verdict"] == "correct"
            independent = correct and not e["hint_used"]
            if not correct:
                dates.clear()
                if e["error_type"] == "concept":
                    if not opened:
                        past = next((m for m in mistakes if m["kp_id"] == topic and
                                     m["status"] == "consolidated" and
                                     m.get("description") == e["feedback"]), None)
                        if past is None:
                            past = dict(id="mis_" + active, kp_id=topic)
                            mistakes.append(past)
                        opened.append(past)
                    for m in opened:
                        m.update(status="open", description=e["feedback"])
                        m.setdefault("depends_on", []).append(active)
            if independent:
                dates.add(day)
                for m in opened:
                    if m["status"] == "verifying" and m.get("practice") == e["artifact"]:
                        m.update(status="consolidated", verified_by=active)
            unresolved = any(m["status"] != "consolidated" for m in opened)
            previous = state.get(topic)
            if not correct or unresolved:
                level, days = "weak", 1
            elif independent and len(dates) >= 2:
                level, days = "mastered", 14 if previous == "mastered" else 7
            else:
                level, days = "consolidating", 3 if independent else 1
            state[topic] = level
            state.setdefault("reviews", {})[topic] = dict(
                next_review_at=(day + timedelta(days=days)).isoformat(), evidence_ids=grades)
    return state, active


async def history(db, sid):
    return list(await db.scalars(select(EducationRecord).where(
        EducationRecord.session_id == sid).order_by(EducationRecord.seq)))


async def apply_scenario_result(result: RoleResult, session: ConsultationSessionRow,
                                db: AsyncSession) -> ScenarioChange:
    payload = ResultPayload.model_validate(result.payload)
    action, data = payload.action, payload.details
    if result.status != "ok" or ACTION_ROLE[action] != result.role:
        raise ValueError("Only successful expert receipts can be persisted")
    records = await history(db, session.session_id)
    for record in records:
        if record.task_id == result.task_id:
            if record.result["receipt"] != result.model_dump():
                raise ValueError("Task replay changed")
            return ScenarioChange.model_validate(record.change)

    if data.get("session_id") != session.session_id:
        raise ValueError("Foreign session receipt")
    if action in ("draft", "revise") and data.get("constraint_version") != session.constraint_version:
        raise ValueError("Stale question constraints")
    if not result.evidence_refs or any(not r.strip() for r in result.evidence_refs):
        raise ValueError("Missing evidence")
    if not payload.artifact or payload.artifact.artifact_id not in result.artifact_refs:
        raise ValueError("Missing artifact version")
    ref = payload.artifact.model_dump()
    topic = data["topic"]
    if action in ("draft", "revise", "inspect", "grade"):
        if session.summary["artifact"] != ref:
            raise ValueError("Stale question")
        prior = [r.result["entry"] for r in records
                 if r.result["entry"]["artifact"]["artifact_id"] == ref["artifact_id"]]
        if action == "revise" and (not prior or prior[-1]["verdict"] != "reject"
                or prior[-1]["artifact"] != data["target"]
                or ref["version"] != prior[-1]["artifact"]["version"] + 1):
            raise ValueError("Revision requires rejected predecessor")
        if action == "grade":
            reviews = [e for e in prior if e["action"] == "inspect"]
            if not reviews or reviews[-1]["artifact"] != ref or reviews[-1]["verdict"] != "approve":
                raise ValueError("Grade requires an approved version")
            if data["answer"] != session.summary["answer"]:
                raise ValueError("Answer mismatch")
            approved = next(r.result["receipt"]["payload"]["details"]["question"]
                            for r in records if r.task_id == reviews[-1]["id"])
            if data["question"] != approved:
                raise ValueError("Question changed after inspection")
            earned = sum(item["earned"] for item in data["marks"])
            maximum = sum(item["maximum"] for item in data["marks"])
            expected = "correct" if earned == maximum else ("partial" if earned else "wrong")
            if (earned, maximum, expected) != (data["score"], data["maximum"], payload.verdict):
                raise ValueError("Invalid grade totals")
        if action == "inspect" and payload.verdict not in ("approve", "reject"):
            raise ValueError("Missing quality decision")

    entry = dict(id=result.task_id, topic=topic, action=action, verdict=payload.verdict, artifact=ref)
    entries = [r.result["entry"] for r in records]
    if action == "grade":
        for key in ("attempt_id", "hint_used", "error_type", "feedback"):
            entry[key] = data[key]
        if any(e.get("attempt_id") == entry["attempt_id"] for e in entries):
            raise ValueError("Attempt already graded")
        timestamp = data.get("submitted_at") or datetime.now(timezone.utc).isoformat()
        entry["day"] = datetime.fromisoformat(timestamp).date().isoformat()
    change = ScenarioChange(artifact_refs=[ref], claim_refs=result.claim_refs)
    if session.mode != "preview" and action in ("grade", "verify", "inspect"):
        before = deepcopy(session.summary["profile"])
        base = deepcopy(before)
        original = session.initial_snapshot["learner_state"]
        base["misconceptions"] = [m for m in before.get("misconceptions", []) if m["kp_id"] != topic]
        base["misconceptions"] += [m for m in original.get("misconceptions", []) if m["kp_id"] == topic]
        base[topic] = original.get(topic, "untested")
        after, active = rebuild(base, entries + [entry], topic)
        if before != after:
            change.state_change = StateChange(before=before, after=after, active_grade_id=active,
                                               withdrawn_ids=[], evidence_refs=result.evidence_refs)
    db.add(EducationRecord(session_id=session.session_id, task_id=result.task_id,
                           result={"entry": entry, "receipt": result.model_dump()},
                           change=change.model_dump()))
    await db.flush()
    return change
