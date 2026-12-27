"""Structural signatures for B2. No dependency on future domain implementations."""
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consultation_session import ConsultationSessionRow
from app.schemas.consultation.contracts import RoleResult
from app.schemas.consultation.phase2 import (
    Artifact, ImportRef, ScenarioChange, ScenarioId, ScenarioInput,
)


class LoadScenario(Protocol):
    async def __call__(self, case_id: ScenarioId) -> ScenarioInput: ...


class ApplyScenarioResult(Protocol):
    async def __call__(
        self, result: RoleResult, session: ConsultationSessionRow, db: AsyncSession,
    ) -> ScenarioChange: ...


class ReadArtifact(Protocol):
    async def __call__(
        self, *, user_id: str, course_id: str, ref: ImportRef, db: AsyncSession,
    ) -> Artifact:
        """Raise LookupError for missing, inaccessible or obsolete references."""
        ...
