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
from app.services.consultation.domain.cases import load_case
from app.services.consultation.runtime import c4_domain, c4_review, sessions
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


def configured_model() -> ChatCompletionClient | None:
    if settings.consultation_mode == "demo":
        return None
    try:
        return ChatCompletionClient(settings)
    except ModelConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@router.post("/courses/{course_id}/consultations", status_code=201)
async def create_consultation(
    course_id: str, body: ConsultationCreate, user: ConsultationUser
) -> ConsultationCreated:
    if await course_service.get_course(course_id) is None:
        raise HTTPException(status_code=404, detail="课程不存在")
    model = configured_model()
    if model is None:
        case = load_demo_case(body.variant)
    else:
        if body.mode != "review":
            raise HTTPException(status_code=422, detail="C4 业务复核仅支持 review 模式。")
        case = await load_case(body.case_id, body.variant)
    return await sessions.create_session(
        course_id, user.user_id, body, case, mode="demo" if model is None else "model",
    )


@router.post("/consultations/{session_id}/events", status_code=202)
async def submit_challenge(
    session_id: str, body: ConsultationChallenge, user: ConsultationUser,
    background_tasks: BackgroundTasks,
) -> ConsultationAccepted:
    model = configured_model()
    mode = "demo" if model is None else "model"
    try:
        submission = await sessions.append_challenge(session_id, user.user_id, body, mode=mode)
    except sessions.ConsultationAlreadySubmitted:
        raise HTTPException(status_code=409, detail="此会诊已提交质疑，请新建会诊。") from None
    except sessions.ConsultationModeChanged:
        raise HTTPException(status_code=409, detail="此会诊的运行模式已变更，请新建会诊。") from None
    if submission is None:
        raise HTTPException(status_code=404, detail="会诊不存在")
    if submission.is_new:
        context = demo_context() if model is None else c4_domain.domain_context(model)
        context.register("coach", c4_review.coach if model is None else c4_review.model_coach)
        background_tasks.add_task(
            c4_review.process_challenge, session_id, submission.receipt.seq, context,
            apply_demo_result if model is None else c4_domain.apply_result,
            model_source=mode, freeze_grade=None if model is None else c4_domain.freeze_grade,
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
