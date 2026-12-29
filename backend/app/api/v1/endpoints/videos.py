"""Private video library and consultation entry point."""

from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from starlette.concurrency import run_in_threadpool

from app.api.v1.endpoints import consultations
from app.api.v1.endpoints.consultations import ConsultationUser
from app.core.config import settings
from app.db import session_scope
from app.models.video import LessonVideo
from app.schemas.consultation.phase2 import Strategy
from app.schemas.consultation.phase2_http import ScenarioCreated
from app.services import course_service
from app.services.consultation.domain.video import TOPIC, bind_video, snapshot
from app.services.consultation.runtime import scenario
from app.services.multimedia import video_learning as media

router = APIRouter(prefix="/courses/{course_id}/videos", tags=["video learning"])


class Cue(BaseModel):
    start: float
    end: float
    text: str


class VideoInfo(BaseModel):
    id: str
    name: str
    status: str
    error: str | None
    model: str
    created_at: datetime


class VideoDetail(VideoInfo):
    cues: list[Cue]


class Selection(BaseModel):
    first: int = Field(ge=0)
    last: int = Field(ge=0)
    strategy: Strategy = "dynamic"


async def owned(course_id, video_id, user):
    async with session_scope() as db:
        row = await db.get(LessonVideo, video_id)
        if not row or row.course_id != course_id or row.user_id != user.user_id:
            raise HTTPException(404, "视频不存在")
        return row


@router.get("", response_model=list[VideoInfo])
async def videos(course_id: str, user: ConsultationUser):
    async with session_scope() as db:
        query = (
            select(LessonVideo)
            .filter_by(course_id=course_id, user_id=user.user_id)
            .order_by(LessonVideo.created_at.desc(), LessonVideo.id.desc())
        )
        return list(await db.scalars(query))


def store(file, path, limit):
    size = 0
    with path.open("xb") as output:
        while chunk := file.read(1024 * 1024):
            if size == 0 and (len(chunk) < 12 or chunk[4:8] != b"ftyp"):
                raise HTTPException(422, "文件头不符合 MP4 格式")
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, "视频超过上传限制")
            output.write(chunk)
    if not size:
        raise HTTPException(422, "文件为空")


@router.post("", status_code=202, response_model=VideoInfo)
async def upload(course_id: str, user: ConsultationUser, file: UploadFile, background: BackgroundTasks):
    if not await course_service.get_course(course_id):
        raise HTTPException(404, "课程不存在")
    name = Path((file.filename or "").replace("\\", "/")).name
    if not name.lower().endswith(".mp4") or len(name) > 255:
        raise HTTPException(422, "请上传 MP4，文件名不超过 255 字符")
    if file.size and file.size > settings.upload_max_bytes:
        raise HTTPException(413, "视频超过上传限制")
    media.VIDEOS.mkdir(parents=True, exist_ok=True)
    video_id = uuid4().hex
    path = media.VIDEOS / f"{video_id}.mp4"
    try:
        await run_in_threadpool(store, file.file, path, settings.upload_max_bytes)
        async with session_scope() as db:
            row = LessonVideo(
                id=video_id,
                name=name,
                user_id=user.user_id,
                course_id=course_id,
                status="processing",
                model=media.model_name(),
            )
            db.add(row)
            await db.flush()
            await db.refresh(row)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    background.add_task(media.process, video_id)
    return row


@router.get("/{video_id}", response_model=VideoDetail)
async def detail(course_id: str, video_id: str, user: ConsultationUser):
    return await owned(course_id, video_id, user)


@router.get("/{video_id}/file")
async def playback(course_id: str, video_id: str, user: ConsultationUser):
    video = await owned(course_id, video_id, user)
    path = media.VIDEOS / f"{video.id}.mp4"
    if not path.is_file():
        raise HTTPException(404, "本地视频文件已丢失")
    return FileResponse(
        path,
        media_type="video/mp4",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/{video_id}/retry", status_code=202)
async def retry(course_id: str, video_id: str, user: ConsultationUser, background: BackgroundTasks):
    video = await owned(course_id, video_id, user)
    async with session_scope() as db:
        result = await db.execute(
            update(LessonVideo)
            .filter_by(id=video.id, status="failed")
            .values(status="processing", error=None, model=media.model_name())
        )
        if not result.rowcount:
            raise HTTPException(409, "仅失败任务可重试")
    background.add_task(media.process, video.id)
    return {"status": "processing"}


@router.post("/{video_id}/consultations", response_model=ScenarioCreated, status_code=201)
async def start(course_id: str, video_id: str, user: ConsultationUser, selection: Selection):
    video = await owned(course_id, video_id, user)
    if video.status != "ready":
        raise HTTPException(409, "视频字幕尚未就绪")
    a, b = selection.first, selection.last
    if not a <= b < len(video.cues) or b - a >= 24:
        raise HTTPException(422, "请选择连续的 1 至 24 条字幕")
    data = snapshot(video, a, b)
    if sum(len(m["text"]) for m in data["materials"]) > 4000:
        raise HTTPException(422, "选中字幕超过 4000 字，请缩小范围")
    model = consultations.configured_model()
    case, context = bind_video(data, model)
    return await scenario.create_video(
        course_id,
        user.user_id,
        context,
        case.constraints,
        selection.strategy,
        {TOPIC: "untested"},
        data,
        "model" if model else "demo",
    )
