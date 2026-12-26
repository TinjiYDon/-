from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from app.api.deps import get_current_user_optional
from app.core.config import settings
from app.schemas.consultation.session import (
    ConsultationAccepted,
    ConsultationChallenge,
    ConsultationCreate,
    ConsultationCreated,
    ConsultationEvent,
    ConsultationSummary,
)
from app.services import course_service
from app.services.auth_service import SessionUser
from app.services.consultation.runtime import c4_review, sessions
from app.services.consultation.runtime.c4_demo import apply_demo_result, demo_context, load_demo_case
from app.services.consultation.runtime.model_client import ChatCompletionClient, ModelConfigurationError


router = APIRouter(tags=["consultations"])


async def require_consultation_user(
    user: Annotated[SessionUser | None, Depends(get_current_user_optional)],
) -> SessionUser:
    if user is None:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


ConsultationUser = Annotated[SessionUser, Depends(require_consultation_user)]


def require_c4_runtime() -> None:
    if settings.consultation_mode == "demo":
        return
    try:
        ChatCompletionClient(settings)
    except ModelConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    raise HTTPException(status_code=503, detail="模型配置已就绪，等待接入 B1 质检和批改角色。")


@router.post("/courses/{course_id}/consultations", status_code=201)
async def create_consultation(
    course_id: str, body: ConsultationCreate, user: ConsultationUser
) -> ConsultationCreated:
    if await course_service.get_course(course_id) is None:
        raise HTTPException(status_code=404, detail="课程不存在")
    require_c4_runtime()
    return await sessions.create_session(course_id, user.user_id, body, load_demo_case(body.variant))


@router.post("/consultations/{session_id}/events", status_code=202)
async def submit_challenge(
    session_id: str, body: ConsultationChallenge, user: ConsultationUser,
    background_tasks: BackgroundTasks,
) -> ConsultationAccepted:
    require_c4_runtime()
    try:
        submission = await sessions.append_challenge(session_id, user.user_id, body)
    except sessions.ConsultationAlreadySubmitted:
        raise HTTPException(status_code=409, detail="此会诊已提交质疑，请新建会诊。") from None
    if submission is None:
        raise HTTPException(status_code=404, detail="会诊不存在")
    if submission.is_new:
        context = demo_context()
        context.register("coach", c4_review.coach)
        background_tasks.add_task(
            c4_review.process_challenge, session_id, submission.receipt.seq, context, apply_demo_result
        )
    return submission.receipt


@router.get("/consultations/{session_id}/events")
async def get_events(
    session_id: str, user: ConsultationUser, after: Annotated[int, Query(ge=0)] = 0
) -> list[ConsultationEvent]:
    events = await sessions.list_events(session_id, user.user_id, after)
    if events is None:
        raise HTTPException(status_code=404, detail="会诊不存在")
    return events


@router.get("/consultations/{session_id}/summary")
async def get_summary(session_id: str, user: ConsultationUser) -> ConsultationSummary:
    summary = await sessions.get_summary(session_id, user.user_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="会诊不存在")
    return summary
