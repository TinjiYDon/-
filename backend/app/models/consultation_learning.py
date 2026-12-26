"""C4 is a single-attempt experiment. Fixture IDs are local to each session."""
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Attempt(Base):
    __tablename__ = "consultation_attempts"
    session_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128))
    course_id: Mapped[str] = mapped_column(String(128))
    case_data: Mapped[dict] = mapped_column(JSON)


class Grade(Base):
    __tablename__ = "consultation_grades"
    session_id: Mapped[str] = mapped_column(
        ForeignKey("consultation_attempts.session_id"), primary_key=True)
    grade_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    previous_id: Mapped[str | None] = mapped_column(String(64))
    data: Mapped[dict] = mapped_column(JSON)


class LearningState(Base):
    __tablename__ = "consultation_learning_states"
    session_id: Mapped[str] = mapped_column(
        ForeignKey("consultation_attempts.session_id"), primary_key=True)
    current: Mapped[dict] = mapped_column(JSON)
    active_grade_id: Mapped[str | None] = mapped_column(String(64))
    phase: Mapped[str] = mapped_column(String(32))
    revision: Mapped[int] = mapped_column(default=1)
    __mapper_args__ = {"version_id_col": revision}


class ReviewEvent(Base):
    __tablename__ = "consultation_review_events"
    session_id: Mapped[str] = mapped_column(
        ForeignKey("consultation_attempts.session_id"), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    receipt: Mapped[dict] = mapped_column(JSON)
    change: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
