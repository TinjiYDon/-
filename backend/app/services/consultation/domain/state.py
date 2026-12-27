"""Transactional C4 writes. The runtime owns the transaction and session version."""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consultation_learning import Attempt, Grade, LearningState, ReviewEvent
from app.schemas.consultation.contracts import CaseInput, RoleResult, StateChange
from app.schemas.consultation.domain.review import Review, snapshot
from .handlers import evidence, missing_evidence, verdict
from .progress import apply_scenario_result as apply_scenario_result


@dataclass(frozen=True)
class SessionBinding:
    session_id: str
    user_id: str
    course_id: str
    case: CaseInput
    constraint_version: int = 1


async def seed_case(session: SessionBinding, db: AsyncSession) -> LearningState:
    sid, case = session.session_id, session.case
    if not all((sid, session.user_id, session.course_id)):
        raise ValueError("Missing session identity")
    attempt = await db.get(Attempt, sid)
    if attempt:
        if (attempt.user_id, attempt.course_id) != (session.user_id, session.course_id):
            raise PermissionError("Session owner or course mismatch")
        if attempt.case_data != case.model_dump(mode="json"):
            raise ValueError("Attempt snapshot changed")
        return await db.get(LearningState, sid, with_for_update=True, populate_existing=True)

    grade = case.initial_grade
    if (case.case_id != "c4" or case.question.get("id") != "q_c4_v1"
            or case.question.get("qa_status") != "approved"
            or grade["id"] != "grade_01" or grade["points"] != {"R1": 0, "R2": 1}
            or grade["score"] != 1 or grade["mode"] != "review" or grade["hint_used"]):
        raise ValueError("Invalid C4 baseline")
    db.add(Attempt(session_id=sid, user_id=session.user_id, course_id=session.course_id,
                   case_data=case.model_dump(mode="json")))
    await db.flush()
    db.add(Grade(session_id=sid, grade_id=grade["id"], data=deepcopy(grade)))
    state = LearningState(session_id=sid, current=deepcopy(case.learner_state),
                          active_grade_id=grade["id"], phase="initial")
    db.add(state)
    await db.flush()
    return state


async def _record(db, state, event_id, receipt, change):
    db.add(ReviewEvent(session_id=state.session_id, event_id=event_id,
                       receipt=receipt, change=change.model_dump(mode="json")))
    state.active_grade_id = change.active_grade_id
    state.current = deepcopy(change.after)
    await db.flush()
    return change


async def freeze_grade(session: SessionBinding, db: AsyncSession) -> StateChange:
    state = await seed_case(session, db)
    event = await db.get(ReviewEvent, (session.session_id, "freeze"))
    if event:
        return StateChange.model_validate(event.change)
    state.phase = "suspended"
    frozen = {**state.current, "pvalue": "needs_review",
              "pvalue_review": {"evidence_ids": [], "next_review_at": None}}
    change = StateChange(before=state.current, after=frozen,
                         active_grade_id=None, withdrawn_ids=[], evidence_refs=["grade_01"])
    return await _record(db, state, "freeze", {}, change)


def _recompute(before, review, case):
    """C4 has one unhinted review attempt and no earlier p-value evidence."""
    after = deepcopy(before)
    withdrawn = []
    if review.verdict == "pending":
        return after, None, withdrawn
    if review.verdict == "uphold":
        after["pvalue"] = "weak"
        after["pvalue_review"] = deepcopy(case.learner_state["pvalue_review"])
        return after, "grade_01", withdrawn

    withdrawn.append("grade_01")
    unresolved = False
    for item in after["misconceptions"]:
        if item["kp_id"] != "pvalue" or item["status"] not in ("open", "explained", "verifying"):
            continue
        if set(item["depends_on"]) == {"grade_01"}:
            item["status"] = "withdrawn"
            withdrawn.append(item["id"])
        else:
            item["depends_on"] = [ref for ref in item["depends_on"] if ref != "grade_01"]
            unresolved = True
    after["pvalue"] = "weak" if unresolved else "consolidating"
    day = datetime.fromisoformat(case.initial_grade["submitted_at"]).date()
    after["pvalue_review"] = {
        "evidence_ids": ["grade_02"],
        "next_review_at": (day + timedelta(days=1 if unresolved else 3)).isoformat(),
    }
    return after, "grade_02", withdrawn


def _validate(result, session):
    case = session.case
    review = Review.model_validate(result.payload)
    if (review.session_id != session.session_id or review.snapshot != snapshot(case)
            or review.constraint_version != session.constraint_version):
        raise ValueError("Stale or unrelated receipt")
    if result.role not in ("inspector", "grader") or result.evidence_refs != evidence(case):
        raise ValueError("Unexpected source or evidence")
    if review.verdict == "pending":
        if result.status != "blocked" or review.score is not None or review.points is not None:
            raise ValueError("Invalid suspension")
    else:
        points = {"R1": int(review.verdict == "overturn"), "R2": 1}
        if (result.role != "grader" or result.status != "ok" or missing_evidence(case)
                or not review.inspection_id or review.inspection_id not in result.artifact_refs
                or not review.assessment or verdict(review.assessment, case.answer) != review.verdict
                or review.points != points or review.score != sum(points.values())):
            raise ValueError("Invalid grade")
    return review


async def apply_result(result: RoleResult, session: SessionBinding, db: AsyncSession) -> StateChange:
    review = _validate(result, session)
    state = await seed_case(session, db)
    key = "result:" + result.task_id
    receipt = result.model_dump(mode="json")
    previous = await db.get(ReviewEvent, (session.session_id, key))
    if previous:
        if previous.receipt != receipt:
            raise ValueError("Task ID reused with different content")
        return StateChange.model_validate(previous.change)
    if state.phase == "resolved":
        raise ValueError("Attempt already resolved")
    if state.phase == "initial":
        await freeze_grade(session, db)
    after, active, withdrawn = _recompute(state.current, review, session.case)
    if review.verdict == "overturn":
        db.add(Grade(session_id=session.session_id, grade_id=active, previous_id="grade_01",
                     data={"attempt_id": session.case.initial_grade["attempt_id"],
                           "points": review.points, "score": review.score, "max_score": 2,
                           "result": "correct", "source": result.task_id,
                           "reason": result.message, "evidence_refs": result.evidence_refs}))
    state.phase = "suspended" if active is None else "resolved"
    change = StateChange(before=state.current, after=after, active_grade_id=active,
                         withdrawn_ids=withdrawn, evidence_refs=result.evidence_refs)
    return await _record(db, state, key, receipt, change)
