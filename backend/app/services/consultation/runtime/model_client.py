"""HTTP model client and per-call usage recording."""
import json
from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel

from app.core.config import Settings
from app.schemas.consultation.contracts import ModelRequest, ModelResponse, Role
from app.services.consultation.runtime.roles import ModelClient


class ModelCallError(RuntimeError):
    """A safe failure code that can be stored in a session event."""


class ModelConfigurationError(ValueError):
    """The model adapter has no usable endpoint configuration."""


class ChatCompletionClient:
    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None):
        self._url = settings.consultation_model_url.strip()
        self._model = settings.consultation_model_name.strip()
        self._key = settings.consultation_model_api_key.get_secret_value().strip()
        self._timeout = settings.consultation_model_timeout
        self._transport = transport
        try:
            url = httpx.URL(self._url)
        except httpx.InvalidURL:
            raise ModelConfigurationError("模型请求地址无效。") from None
        if url.scheme not in {"http", "https"} or not url.host or not self._model:
            raise ModelConfigurationError("请配置模型请求地址和模型名称。")

    async def generate(self, request: ModelRequest) -> ModelResponse:
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                response = await client.post(self._url, headers=headers, json={
                    "model": self._model,
                    **({"max_tokens": request.max_tokens} if request.max_tokens else {}),
                    "messages": [{"role": "user", "content": request.prompt}],
                    "response_format": {"type": "json_object"},
                })
            response.raise_for_status()
        except httpx.TimeoutException:
            raise ModelCallError("timeout") from None
        except httpx.HTTPStatusError as exc:
            raise ModelCallError(f"http_{exc.response.status_code}") from None
        except httpx.RequestError:
            raise ModelCallError("connection_error") from None

        try:
            body = response.json()
            output = json.loads(body["choices"][0]["message"]["content"])
            usage = body.get("usage") or {}
            return ModelResponse(
                usage_id=uuid4().hex, output=output, input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
            )
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise ModelCallError("invalid_response") from None


class ModelCallRecord(BaseModel):
    usage_id: str
    task_id: str
    role: Role
    source: Literal["demo", "model"]
    elapsed_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    error: str | None = None


class RecordingModelClient:
    def __init__(
        self, client: ModelClient, source: Literal["demo", "model"],
        record: Callable[[ModelCallRecord], Awaitable[None]],
    ):
        self._client = client
        self._source = source
        self._record = record

    async def generate(self, request: ModelRequest) -> ModelResponse:
        started = perf_counter()
        common = {"task_id": request.task_id, "role": request.role, "source": self._source}
        try:
            response = await self._client.generate(request)
        except Exception as exc:
            code = str(exc) if isinstance(exc, ModelCallError) else "client_error"
            await self._record(ModelCallRecord(
                **common, usage_id=uuid4().hex, elapsed_ms=round((perf_counter() - started) * 1000),
                error=code,
            ))
            raise ModelCallError(code) from None
        await self._record(ModelCallRecord(
            **common, usage_id=response.usage_id,
            elapsed_ms=round((perf_counter() - started) * 1000),
            input_tokens=response.input_tokens, output_tokens=response.output_tokens,
        ))
        return response
