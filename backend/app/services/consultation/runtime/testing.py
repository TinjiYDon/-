"""Explicit test dependency for offline role tests."""
from collections import deque
from collections.abc import Iterable

from app.schemas.consultation.contracts import ModelRequest, ModelResponse


class FakeModelClient:
    def __init__(self, responses: Iterable[ModelResponse]):
        self.requests: list[ModelRequest] = []
        self._responses = deque(responses)

    async def generate(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request.model_copy(deep=True))
        if not self._responses:
            raise RuntimeError("No remaining test response")
        return self._responses.popleft().model_copy(deep=True)
