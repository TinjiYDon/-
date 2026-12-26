import asyncio
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.consultation_session import ConsultationEventRow, ConsultationSessionRow
from app.schemas.consultation.session import ConsultationChallenge, ConsultationCreate


def test_reject_invalid_consultation_input():
    data = {"case_id": "c4", "variant": "pending", "mode": "review", "goal": " 复核 R1 "}
    assert ConsultationCreate.model_validate(data).goal == "复核 R1"
    for field, invalid in [("case_id", "unknown"), ("variant", "unknown"), ("goal", " ")]:
        with pytest.raises(ValidationError):
            ConsultationCreate.model_validate({**data, field: invalid})
    with pytest.raises(ValidationError):
        ConsultationChallenge(request_id="req-1", kind="challenge", content="   ")
    with pytest.raises(ValidationError):
        ConsultationChallenge(request_id=" ", kind="challenge", content="请复核 R1")


def test_store_session_and_event_and_enforce_request_uniqueness():
    async def check():
        await db.init_db()
        session_id = uuid4().hex
        async with db.session_scope() as session:
            session.add(ConsultationSessionRow(
                session_id=session_id, user_id="demo-user", course_id="demo-course",
                case_id="c4", variant="pending", mode="review", goal="复核 R1",
                initial_snapshot={"learner_state": {"pvalue": "weak"}}, last_seq=1,
            ))
        async with db.session_scope() as session:
            session.add(ConsultationEventRow(
                session_id=session_id, seq=1, request_id="req-1",
                kind="challenge", author="demo-user", content="请复核 R1",
            ))
        with pytest.raises(IntegrityError):
            async with db.session_scope() as session:
                session.add(ConsultationEventRow(
                    session_id=session_id, seq=2, request_id="req-1",
                    kind="challenge", author="demo-user", content="重复提交",
                ))
        async with db.session_scope() as session:
            row = await session.get(ConsultationSessionRow, session_id)
            events = (await session.scalars(select(ConsultationEventRow).where(
                ConsultationEventRow.session_id == session_id
            ))).all()
            assert row.initial_snapshot["learner_state"] == {"pvalue": "weak"}
            assert row.summary is None
            assert [(event.seq, event.content) for event in events] == [(1, "请复核 R1")]

    asyncio.run(check())
