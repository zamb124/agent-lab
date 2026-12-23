"""Stream HTTP-ошибка LLM-транспорта: тело 400 читается, ResponseNotRead не подменяет статус."""

from __future__ import annotations

import httpx2
import pytest
from a2a.helpers.proto_helpers import new_text_message
from a2a.types import Role
from fastapi.responses import Response

from core.ai.llm_config import LLMCallConfig, router_connection_id
from core.clients.llm.client import LLMClient
from tests.core.http_proxy_helpers import install_mock_httpx_client, unread_json_response
from tests.fixtures.llm_runtime import make_test_cooldowns
from tests.fixtures.openai_emulator import OpenAIEmulator, router_refusal, sse_text


@pytest.mark.asyncio
async def test_stream_unread_http_400_raises_http_status_error_with_body(
    monkeypatch: pytest.MonkeyPatch, openai_api: OpenAIEmulator,
) -> None:
    """HuggingFace-подобный stream 400: HTTPStatusError с телом, не ResponseNotRead."""
    error_body = (
        b'{"error":{"message":"The model nvidia/NVIDIA-Nemotron-3-Ultra-550B-A55B-NVFP4 '
        b'is too large to be loaded"}}'
    )

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == f"{openai_api.base_url}/chat/completions"
        assert "test-key" not in str(request.headers)
        return unread_json_response(request, 400, error_body)

    install_mock_httpx_client(monkeypatch, handler)
    monkeypatch.setattr("core.http.client._platform_proxy_active", lambda: True)

    client = LLMClient(
        cooldowns=make_test_cooldowns(),
        model="nvidia/NVIDIA-Nemotron-3-Ultra-550B-A55B-NVFP4",
        connection_id=router_connection_id("huggingface", "test-key"),
        base_url="https://router.huggingface.co/v1",
        llm_provider="huggingface",
        timeout=5.0,
        first_token_timeout=5.0,
    )

    with pytest.raises(httpx2.HTTPStatusError) as exc_info:
        async for _event in client.stream(
            [new_text_message("ping", role=Role.ROLE_USER)],
            flow_turn=openai_api.turn(),
        ):
            raise AssertionError("stream must fail before first event")

    http_error = exc_info.value
    assert http_error.response.status_code == 400
    assert "too large" in http_error.response.text


async def test_no_unsigned_delivery(openai_api: OpenAIEmulator) -> None:
    client = LLMClient(
        cooldowns=make_test_cooldowns(), model="test", llm_provider="openai",
        connection_id=router_connection_id("openai", "test-key"), base_url=openai_api.base_url,
    )
    with pytest.raises(ValueError, match="signed Router turn"):
        _ = await client.chat([new_text_message("ping", role=Role.ROLE_USER)], flow_turn=None)
    assert not openai_api.requests


@pytest.mark.parametrize("case", ["missing_id", "mismatched_id", "unconfirmed", "wrong_status", "redirect", "missing_receipt"])
async def test_bad_gateway_response_never_replays(openai_api: OpenAIEmulator, case: str) -> None:
    def reply() -> Response:
        if case == "redirect":
            return Response(status_code=307, headers={"Location": f"{openai_api.base_url}/chat/completions"})
        if case == "missing_receipt":
            response = sse_text("unconfirmed")()
            response.headers["x-request-id"] = ""
            return response
        response = router_refusal(429)
        if case == "wrong_status":
            response.status_code = 503
        elif case == "unconfirmed":
            del response.headers["x-linnex-model-refused"]
        else:
            response.headers["x-request-id"] = "" if case == "missing_id" else "other"
        return response

    openai_api.models.update({"first": reply, "reserve": sse_text("unexpected")})
    client = LLMClient(
        cooldowns=make_test_cooldowns(), model="first", llm_provider="openai",
        connection_id=router_connection_id("openai", "test-key"), base_url="https://provider.invalid/v1",
        candidates=[LLMCallConfig(
            model=name, provider="openai",
        ).with_connection(router_connection_id("openai", "test-key"), base_url="https://provider.invalid/v1") for name in ("first", "reserve")],
    )
    with pytest.raises(ValueError if case == "missing_receipt" else httpx2.HTTPStatusError):
        _ = await client.chat([new_text_message("ping", role=Role.ROLE_USER)], flow_turn=openai_api.turn())
    assert [request.model for request in openai_api.requests] == ["first"]
