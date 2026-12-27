"""Persistence for authenticated consultation sessions and their event streams."""
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models.consultation_session import ConsultationEventRow, ConsultationSessionRow
from app.schemas.consultation.contracts import CaseInput
from app.schemas.consultation.phase2_http import ScenarioEvent, ScenarioSummary
from app.schemas.consultation.session import (
    ConsultationAccepted,
    ConsultationChallenge,
    ConsultationCreate,
    ConsultationCreated,
    ConsultationEvent,
    ConsultationSummary,
)


class ConsultationAlreadySubmitted(Exception):
    """A C4 session has one review. Retries use the original request ID."""


class ConsultationModeChanged(Exception):
    """A persisted case belongs to a different execution mode."""


@dataclass(frozen=True)
class ChallengeSubmission:
    receipt: ConsultationAccepted
    is_new: bool


def owned_session(session_id: str, user_id: str):
    return (
        ConsultationSessionRow.session_id == session_id,
        ConsultationSessionRow.user_id == user_id,
    )


async def get_owned_session(
    db: AsyncSession, session_id: str, user_id: str
) -> ConsultationSessionRow | None:
    return await db.scalar(select(ConsultationSessionRow).where(*owned_session(session_id, user_id)))


async def create_session(
    course_id: str, user_id: str, body: ConsultationCreate, case: CaseInput, *, mode: str = "demo"
) -> ConsultationCreated:
    snapshot = {**case.model_dump(mode="json"), "execution_mode": mode}
    if getattr(body, "strategy", "dynamic") == "round_robin":
        snapshot["strategy"] = "round_robin"
    async with session_scope() as db:
        row = ConsultationSessionRow(
            session_id=uuid4().hex,
            course_id=course_id,
            user_id=user_id,
            mode=body.mode,
            goal=body.goal,
            case_id=case.case_id,
            variant=case.variant,
            initial_snapshot=snapshot,
        )
        db.add(row)
        await db.flush()
        return ConsultationCreated(
            session_id=row.session_id, status=row.status, initial_state=snapshot
        )


async def append_challenge(
    session_id: str, user_id: str, body: ConsultationChallenge, *, mode: str = "demo"
) -> ChallengeSubmission | None:
    async with session_scope() as db:
        # Serialize writers with an UPDATE before reading. SQLite also needs the
        # write to come first to avoid upgrading an old snapshot to a writer.
        row = await db.scalar(
            update(ConsultationSessionRow)
            .where(*owned_session(session_id, user_id))
            .values(last_seq=ConsultationSessionRow.last_seq)
            .returning(ConsultationSessionRow)
        )
        if row is None:
            return None
        previous_seq = await db.scalar(
            select(ConsultationEventRow.seq).where(
                ConsultationEventRow.session_id == session_id,
                ConsultationEventRow.request_id == body.request_id,
            )
        )
        if previous_seq is not None:
            return ChallengeSubmission(
                ConsultationAccepted(
                    session_id=session_id, request_id=body.request_id, seq=previous_seq
                ),
                is_new=False,
            )
        if row.status != "ready":
            raise ConsultationAlreadySubmitted
        if row.initial_snapshot.get("execution_mode", "demo") != mode:
            raise ConsultationModeChanged
        row.status = "processing"
        row.last_seq += 1
        db.add(ConsultationEventRow(
            session_id=session_id, seq=row.last_seq, request_id=body.request_id,
            kind=body.kind, author=user_id, content=body.content,
        ))
        return ChallengeSubmission(
            ConsultationAccepted(
                session_id=session_id, request_id=body.request_id, seq=row.last_seq
            ),
            is_new=True,
        )


def case_from_snapshot(snapshot: dict) -> CaseInput:
    return CaseInput.model_validate({
        key: value for key, value in snapshot.items() if key not in ("execution_mode", "strategy")
    })


async def list_events(
    session_id: str, user_id: str, after: int
) -> list[ConsultationEvent | ScenarioEvent] | None:
    async with session_scope() as db:
        row = await get_owned_session(db, session_id, user_id)
        if row is None:
            return None
        events = await db.scalars(
            select(ConsultationEventRow)
            .where(ConsultationEventRow.session_id == session_id, ConsultationEventRow.seq > after)
            .order_by(ConsultationEventRow.seq)
        )
        schema = ScenarioEvent if row.case_id != "c4" or row.initial_snapshot.get("strategy") else ConsultationEvent
        return [schema.model_validate(event, from_attributes=True) for event in events]


async def get_summary(session_id: str, user_id: str) -> ConsultationSummary | ScenarioSummary | None:
    async with session_scope() as db:
        row = await get_owned_session(db, session_id, user_id)
        if row is None:
            return None
        if row.case_id != "c4":
            from .scenario import public_summary
            return public_summary(row)
        return ConsultationSummary(
            **(row.summary or {}), session_id=session_id, status=row.status,
            initial_state=row.initial_snapshot,
        )
