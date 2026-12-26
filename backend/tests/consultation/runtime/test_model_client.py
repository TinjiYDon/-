import asyncio
import json

import httpx
import pytest

from app.core.config import Settings
from app.schemas.consultation.contracts import ModelRequest
from app.services.consultation.runtime.model_client import ChatCompletionClient, ModelCallError


def test_http_client_parses_json_and_reports_usage():
    def handler(request):
        assert request.headers["authorization"] == "Bearer test-key"
        assert json.loads(request.content)["messages"] == [{"role": "user", "content": "p-value"}]
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"reason":"review failed"}'}}],
            "usage": {"prompt_tokens": 13, "completion_tokens": 6},
        })

    client = ChatCompletionClient(Settings(
        consultation_model_url="https://model.invalid/v1/chat/completions",
        consultation_model_name="example", consultation_model_api_key="test-key  ",
    ), transport=httpx.MockTransport(handler))
    response = asyncio.run(client.generate(ModelRequest(role="coach", task_id="t1", prompt="p-value")))
    assert response.usage_id
    assert response.output == {"reason": "review failed"}
    assert (response.input_tokens, response.output_tokens) == (13, 6)


@pytest.mark.parametrize("error", ["timeout", "http_429", "invalid_response"])
def test_http_errors_are_sanitized(error):
    def handler(request):
        if error == "timeout":
            raise httpx.ReadTimeout("private network detail", request=request)
        if error == "http_429":
            return httpx.Response(429, text="private provider data")
        return httpx.Response(200, json={"choices": [{"message": {"content": "private body"}}]})

    client = ChatCompletionClient(Settings(
        consultation_model_url="https://model.invalid/chat", consultation_model_name="example",
    ), transport=httpx.MockTransport(handler))
    with pytest.raises(ModelCallError, match=f"^{error}$"):
        asyncio.run(client.generate(ModelRequest(role="coach", task_id="t1", prompt="p-value")))
