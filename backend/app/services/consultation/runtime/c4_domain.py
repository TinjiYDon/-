"""Connect the consultation event loop to the B1 case and grading services."""
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consultation_session import ConsultationSessionRow
from app.schemas.consultation.contracts import RoleResult
from app.services.consultation.domain import handlers, state
from app.services.consultation.runtime.roles import ModelClient, RoleContext
from app.services.consultation.runtime.sessions import case_from_snapshot


def domain_context(model_client: ModelClient) -> RoleContext:
    context = RoleContext(model_client)
    context.register("inspector", handlers.inspector)
    context.register("grader", handlers.grader)
    return context


def _binding(row: ConsultationSessionRow) -> state.SessionBinding:
    return state.SessionBinding(
        session_id=row.session_id,
        user_id=row.user_id,
        course_id=row.course_id,
        case=case_from_snapshot(row.initial_snapshot),
        constraint_version=row.constraint_version,
    )


async def freeze_grade(row: ConsultationSessionRow, db: AsyncSession):
    return await state.freeze_grade(_binding(row), db)


async def apply_result(result: RoleResult, row: ConsultationSessionRow, db: AsyncSession):
    return await state.apply_result(result, _binding(row), db)
