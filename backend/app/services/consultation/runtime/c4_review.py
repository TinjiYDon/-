"""Run one C4 review from the persisted challenge and role receipts."""
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models.consultation_session import ConsultationEventRow, ConsultationSessionRow
from app.schemas.consultation.contracts import ModelRequest, Role, RoleResult, RoleTask, StateChange
from app.services.consultation.runtime.model_client import ModelCallRecord
from app.services.consultation.runtime.roles import RoleContext, run_role
from app.services.consultation.runtime.sessions import case_from_snapshot
from .scenario import BudgetExceeded, Meter
from .scheduler import MAX_DISPATCH, choose


logger = logging.getLogger(__name__)
ApplyResult = Callable[[RoleResult, ConsultationSessionRow, AsyncSession], Awaitable[StateChange]]
FreezeGrade = Callable[[ConsultationSessionRow, AsyncSession], Awaitable[StateChange]]


class ReviewChanged(Exception):
    """The recorded context changed while the review was running."""


async def coach(task: RoleTask, _context: RoleContext) -> RoleResult:
    verdict = task.input.get("verdict")
    action, message = {
        None: ("inspect", "学生对判分提出质疑，先暂停旧判，再请质检复核。"),
        "overturn": ("regrade", "质检确认评分遗漏，请批改角色按复核意见重评。"),
        "uphold": ("restore", "质检发现原答缺少必要条件，进入原判确认流程。"),
        "pending": ("defer", "质检发现评分依据缺失，保留待核实状态。"),
    }[verdict]
    return RoleResult(
        role="coach", task_id=task.task_id, status="ok", message=message,
        payload={"action": action}, artifact_refs=[], claim_refs=[], evidence_refs=task.refs,
        usage_refs=[],
    )


async def model_coach(task: RoleTask, context: RoleContext) -> RoleResult:
    permitted = await coach(task, context)
    action = permitted.payload["action"]
    data = {
        "stage": "receipt" if task.input.get("verdict") else "challenge",
        "verdict": task.input.get("verdict"),
        "allowed_actions": [action],
        "evidence_refs": task.refs,
    }
    response = await context.model_client.generate(ModelRequest(
        role="coach", task_id=task.task_id,
        prompt=(
            "你是学习会诊教练。根据阶段、质检结论和可执行动作选择下一步。"
            "只返回 JSON 对象，action 必须是 allowed_actions 中的动作，"
            "reason 用一句中文说明依据，勿补造原答或评分细则。\n"
            + json.dumps(data, ensure_ascii=False)
        ),
    ))
    reason = response.output.get("reason")
    if response.output.get("action") != action or not isinstance(reason, str) or not reason.strip():
        raise ValueError("Model coach returned an invalid decision")
    return permitted.model_copy(update={
        "payload": {**permitted.payload, "model_reason": reason.strip()[:300]},
        "usage_refs": [response.usage_id],
    })


def _append(
    db: AsyncSession, row: ConsultationSessionRow, *, kind: str, author: str,
    content: str, refs: list[str], payload: dict[str, Any],
) -> str:
    row.last_seq += 1
    db.add(ConsultationEventRow(
        session_id=row.session_id, seq=row.last_seq, kind=kind, author=author,
        content=content, refs=refs, payload=payload,
    ))
    return f"event:{row.last_seq}"


async def _lock_review(db: AsyncSession, session_id: str, version: int) -> ConsultationSessionRow:
    row = await db.scalar(
        update(ConsultationSessionRow)
        .where(
            ConsultationSessionRow.session_id == session_id,
            ConsultationSessionRow.status == "processing",
            ConsultationSessionRow.constraint_version == version,
        )
        .values(last_seq=ConsultationSessionRow.last_seq)
        .returning(ConsultationSessionRow)
    )
    if row is None:
        raise ReviewChanged
    return row


async def process_challenge(
    session_id: str, seq: int, context: RoleContext, apply_result: ApplyResult,
    *, model_source: Literal["demo", "model"] = "demo",
    freeze_grade: FreezeGrade | None = None,
) -> None:
    async with session_scope() as db:
        row = await db.get(ConsultationSessionRow, session_id)
        event = await db.get(ConsultationEventRow, (session_id, seq))
        if row is None or row.status != "processing" or event is None or event.kind != "challenge":
            return
        version = row.constraint_version
        fixed = row.initial_snapshot.get("strategy") == "round_robin"
        case = case_from_snapshot(row.initial_snapshot)
        inputs = {"case": case.model_dump(mode="json"), "challenge": event.content}

    dispatches = 0
    rotation = {"strategy": "round_robin", "cursor": 0}

    async def dispatch(role: Role, name: str, refs: list[str], **extra: Any) -> RoleResult:
        nonlocal dispatches
        if role != "coach":
            if dispatches >= MAX_DISPATCH:
                raise BudgetExceeded
            dispatches += 1
        task_id = f"{session_id}:{seq}:{name}"
        if role != "coach" and (fixed or model_source == "model"):
            # In C4 only a disputed grade and later its inspection are legal inputs.
            action = "inspect" if name == "inspect" else "grade"
            skipped = choose(rotation, [action])[1] if fixed else []
            async with session_scope() as db:
                row = await _lock_review(db, session_id, version)
                for empty in skipped:
                    _append(db, row, kind="noop", author=empty, content="无合法输入，跳过",
                            refs=refs, payload={"strategy": "round_robin"})
                _append(db, row, kind="decision", author="system", content="启动复核专家任务",
                        refs=refs, payload={"strategy": "round_robin" if fixed else "dynamic",
                                       "action": action, "task_id": task_id, "role": role,
                                       "usage_refs": []})
        return await run_role(role, RoleTask(
            task_id=task_id, session_id=session_id,
            constraint_version=version, refs=refs, input={**inputs, **extra},
        ), context)

    async def record_result(result: RoleResult, kind: str, triggers: list[str]) -> str:
        async with session_scope() as db:
            row = await _lock_review(db, session_id, version)
            return _append(
                db, row, kind=kind, author=result.role, content=result.message,
                refs=list(dict.fromkeys([*triggers, *result.evidence_refs])),
                payload=result.model_dump(mode="json"),
            )

    challenge = f"event:{seq}"

    async def record_model_call(call: ModelCallRecord) -> None:
        async with session_scope() as db:
            row = await _lock_review(db, session_id, version)
            _append(
                db, row, kind="model_call", author=call.role,
                content="模型调用失败。" if call.error else "模型调用完成。",
                refs=[challenge], payload=call.model_dump(mode="json"),
            )

    context.model_client = Meter(
        context.model_client, dict(source=model_source, calls=0, tokens=0), record_model_call
    )
    try:
        plan = await dispatch("coach", "plan", [challenge])
        decision = await record_result(plan, "decision", [challenge])
        if plan.status != "ok" or plan.payload.get("action") != "inspect":
            raise ValueError("Coach did not issue a valid review decision")
        async with session_scope() as db:
            row = await _lock_review(db, session_id, version)
            if freeze_grade is not None:
                paused = await freeze_grade(row, db)
            else:
                before = case.learner_state
                paused = StateChange(
                    before=before, after={**before, "pvalue": "needs_review"}, active_grade_id=None,
                    withdrawn_ids=[], evidence_refs=[challenge, decision],
                )
            row.summary = {"state_change": paused.model_dump(mode="json")}
            _append(db, row, kind="state_change", author="system", content="已暂停原判对学情的影响。",
                    refs=list(dict.fromkeys([challenge, decision, *paused.evidence_refs])),
                    payload=paused.model_dump(mode="json"))

        inspection = await dispatch("inspector", "inspect", [decision])
        inspection_ref = await record_result(inspection, "receipt", [decision])
        verdict = inspection.payload.get("verdict")
        expected_status = {"overturn": "ok", "uphold": "ok", "pending": "blocked"}
        if verdict not in expected_status or inspection.status != expected_status[verdict]:
            raise ValueError("Inspector returned an invalid receipt")
        review = await dispatch("coach", "review", [inspection_ref], verdict=verdict)
        review_ref = await record_result(review, "decision", [inspection_ref])
        action = {"overturn": "regrade", "uphold": "restore", "pending": "defer"}[verdict]
        if review.status != "ok" or review.payload.get("action") != action:
            raise ValueError("Coach decision does not match the review receipt")

        result = inspection
        result_ref = inspection_ref
        if action == "regrade" or (action == "restore" and freeze_grade is not None):
            result = await dispatch(
                "grader", "regrade", [review_ref, inspection_ref],
                inspection=inspection.model_dump(mode="json"),
            )
            result_ref = await record_result(result, "receipt", [review_ref, inspection_ref])
            if result.status == "blocked" and result.payload.get("verdict") == "pending":
                verdict = "pending"
            elif result.status != "ok" or result.payload.get("verdict") != verdict:
                raise ValueError("Grader returned an invalid receipt")

        async with session_scope() as db:
            row = await _lock_review(db, session_id, version)
            change = await apply_result(result, row, db)
            refs = list(dict.fromkeys([result_ref, review_ref, *change.evidence_refs]))
            state_ref = _append(
                db, row, kind="state_change", author="system", content="已保存复核后的学情。",
                refs=refs, payload=change.model_dump(mode="json"),
            )
            row.status = "needs_review" if verdict == "pending" else "completed"
            row.summary = {
                "verdict": verdict, "state_change": change.model_dump(mode="json"),
                "evidence_refs": [state_ref, *refs],
                "unresolved": [result.message] if verdict == "pending" else [],
            }
    except BudgetExceeded:
        async with session_scope() as db:
            row = await _lock_review(db, session_id, version)
            message = "预算耗尽，停止派单，判分待核实。"
            ref = _append(db, row, kind="error", author="system", content=message,
                          refs=[challenge], payload={"reason": "budget"})
            row.status = "needs_review"
            row.summary = {**(row.summary or {}), "unresolved": [message], "evidence_refs": [ref]}
    except ReviewChanged:
        logger.info("Discarded stale C4 review for %s", session_id)
    except Exception:
        logger.exception("C4 review failed for %s", session_id)
        try:
            async with session_scope() as db:
                row = await _lock_review(db, session_id, version)
                message = "复核执行失败，请新建会诊后重试。"
                error_ref = _append(db, row, kind="error", author="system", content=message,
                                    refs=[challenge], payload={})
                row.status = "failed"
                row.summary = {
                    **(row.summary or {}), "unresolved": [message], "evidence_refs": [error_ref],
                }
        except ReviewChanged:
            logger.info("Discarded stale C4 failure for %s", session_id)
