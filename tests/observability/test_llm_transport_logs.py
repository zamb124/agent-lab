"""Real compatible HTTP traffic must produce diagnostics without content or credentials."""

import httpx2
import pytest

from core.clients.llm.client import LLMClient
from tests.fixtures.billing import make_test_billing_service
from tests.fixtures.llm_runtime import make_test_cooldowns
from tests.fixtures.messages import text_message
from tests.fixtures.openai_emulator import OpenAIEmulator, json_reply, sse_text


@pytest.mark.parametrize("streaming", [False, True])
async def test_llm_transport_does_not_log_payloads(
    openai_api: OpenAIEmulator, observability_caplog: pytest.LogCaptureFixture, streaming: bool,
) -> None:
    marker = "test-private-payload"
    client = LLMClient(
        model="private-test", api_key=marker, base_url=openai_api.base_url, llm_provider="openai",
        billing_service=make_test_billing_service(), cooldowns=make_test_cooldowns(),
        extra_request_headers={"X-API-Key": marker, "X-Title": marker},
    )
    openai_api.models["private-test"] = (
        sse_text(marker) if streaming else json_reply(200, {"choices": [{"message": {"content": marker}}]})
    )

    async def ask() -> None:
        if streaming:
            _ = await client.chat([text_message(marker)])
        else:
            _ = await client.invoke([text_message(marker)])

    await ask()
    openai_api.models["private-test"] = json_reply(500, {"error": marker})
    with pytest.raises(httpx2.HTTPStatusError):
        await ask()
    assert len(openai_api.requests) == 2
    for request in openai_api.requests:
        assert request.headers["authorization"] == "Bearer " + marker
        assert request.headers["x-api-key"] == request.headers["x-title"] == marker
    messages = [
        rec.getMessage() for rec in observability_caplog.records
        if rec.name in {"core.clients.llm.transport", "core.clients.llm.logging"}
    ]
    assert messages and all(marker not in message for message in messages)
