"""Run one role using session-specific dependencies."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

from app.schemas.consultation.contracts import (
    ModelRequest, ModelResponse, Role, RoleResult, RoleTask,
)


class ModelClient(Protocol):
    async def generate(self, request: ModelRequest) -> ModelResponse: ...


Handler = Callable[[RoleTask, "RoleContext"], Awaitable[RoleResult]]


@dataclass
class RoleContext:
    model_client: ModelClient
    handlers: dict[Role, Handler] = field(default_factory=dict, init=False)

    def register(self, role: Role, handler: Handler) -> None:
        if role in self.handlers:
            raise ValueError(f"Role already registered: {role}")
        self.handlers[role] = handler


async def run_role(role: Role, task: RoleTask, context: RoleContext) -> RoleResult:
    if role not in context.handlers:
        raise LookupError(f"Role not registered: {role}")
    result = await context.handlers[role](task, context)
    if result.task_id != task.task_id or result.role != role:
        raise ValueError("Response does not match requested task and role")
    return result
