"""Real compatible HTTP traffic must produce diagnostics without content or credentials."""

import httpx2
import pytest

from core.ai.llm_config import router_connection_id
from core.clients.llm.client import LLMClient
from tests.fixtures.llm_runtime import make_test_cooldowns
from tests.fixtures.messages import text_message
from tests.fixtures.openai_emulator import OpenAIEmulator, json_reply, sse_text


@pytest.mark.parametrize("streaming", [False, True])
async def test_llm_transport_does_not_log_payloads(
    openai_api: OpenAIEmulator, observability_caplog: pytest.LogCaptureFixture, streaming: bool,
) -> None:
    marker = "test-private-payload"
    client = LLMClient(
        model="private-test", connection_id=router_connection_id("openai", marker), base_url=openai_api.base_url, llm_provider="openai",
        cooldowns=make_test_cooldowns(),
    )
    openai_api.models["private-test"] = sse_text(marker)

    async def ask() -> None:
        if streaming:
            async for _ in client.stream([text_message(marker)], flow_turn=openai_api.turn()):
                pass
        else:
            _ = await client.chat([text_message(marker)], flow_turn=openai_api.turn())

    await ask()
    openai_api.models["private-test"] = json_reply(500, {"error": marker})
    with pytest.raises(httpx2.HTTPStatusError):
        await ask()
    assert len(openai_api.requests) == 2
    for request in openai_api.requests:
        assert marker not in str(request.headers)
        assert "x-api-key" not in request.headers and "x-title" not in request.headers
    messages = [
        rec.getMessage() for rec in observability_caplog.records
        if rec.name in {"core.clients.llm.transport", "core.clients.llm.logging"}
    ]
    assert messages and all(marker not in message for message in messages)
