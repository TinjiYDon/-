from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.services import storage


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from app.db import init_db

    try:
        await init_db()
        # The local ASR worker runs inside this single server process.
        from sqlalchemy import update
        from app.db import session_scope
        from app.models.video import LessonVideo

        async with session_scope() as db:
            await db.execute(update(LessonVideo).filter_by(status="processing").values(
                status="failed", error="服务重启中断转写，请重试。"))
    except Exception:
        # PG may be offline during pure unit tests; services will raise on use.
        pass
    if settings.init_media_bucket:
        try:
            storage.ensure_media_bucket()
        except Exception:
            # MinIO may be offline during pure API dev; upload endpoints will 503.
            pass
    yield
    # TODO: graceful shutdown


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/health", tags=["health"])
async def health_root():
    return {"status": "ok", "service": settings.app_name}
