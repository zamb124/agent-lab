"""Интеграционное покрытие fallback кандидатов LLMClient.

Эти тесты намеренно проходят через реальный путь httpx2/OpenAI-compatible.
Каждый тест получает собственный маршрут общего HTTP-эмулятора.

Короткие first_token_timeout используются только там, где таймаут ДОЛЖЕН
сработать (проверка запрета повтора) — parallel-safe под xdist без сериализации.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import suppress

import httpx2
import pytest
from a2a.helpers.proto_helpers import get_message_text
from a2a.types import (
    Message,
    Part,
    TaskArtifactUpdateEvent,
    TaskStatusUpdateEvent,
)
from a2a.types.a2a_pb2 import (
    ROLE_USER,
)

from core.a2a.codec import mapping_from_struct
from core.ai.free_pool import PLATFORM_PAID_FALLBACK_SOURCE
from core.ai.llm_config import LLMCallConfig
from core.ai.providers import LINNEX_LLM_AUTO_MODEL, LINNEX_LLM_PROVIDER
from core.ai.runtime import should_use_platform_default_free_pool
from core.billing.service import COST_ORIGIN_COMPANY, BillingService
from core.clients.llm.client import LLMClient
from core.clients.llm.errors import LLMStreamIncompleteError
from core.clients.llm.messages import StreamEvent
from core.config import BaseSettings, get_settings, set_settings
from core.config.models import (
    LLMConfig,
    ModelConfig,
    OpenAIProviderConfig,
    OpenRouterProviderConfig,
    PlatformFreePoolConfig,
    PlatformFreePoolPaidFallbackConfig,
)
from core.llm_context import LLMContextBudget, LLMContextProfile, LLMContextRetrievalPolicy
from core.models.exchange_rate import ExchangeRate
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow
from tests.fixtures.billing import make_test_billing_service
from tests.fixtures.llm_runtime import (
    make_test_cooldowns,
    make_test_llm_client_factory,
    production_llm_env,
)
from tests.fixtures.messages import text_message
from tests.fixtures.openai_emulator import OpenAIEmulator, json_reply, rate_limited, sse_text

_NO_PARAMETERS: frozenset[str] = frozenset()
_TEXT_INPUT = frozenset({"text"})


def _candidate(
    model: str,
    *,
    base_url: str,
    provider: str = "openai",
    supported_parameters: frozenset[str] = _NO_PARAMETERS,
    source: str = "test",
    context_length: int | None = None,
    input_modalities: frozenset[str] = _TEXT_INPUT,
) -> LLMCallConfig:
    return LLMCallConfig(
        provider=provider,
        model=model,
        api_key="test-key",
        base_url=base_url,
        source=source,
        supported_parameters=supported_parameters,
        input_modalities=input_modalities,
        output_modalities=frozenset({"text"}),
        context_length=context_length,
    )


def _client_for(candidates: list[LLMCallConfig]) -> LLMClient:
    primary = candidates[0]
    assert primary.model is not None and primary.api_key is not None
    return LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model=primary.model,
        api_key=primary.api_key,
        base_url=candidates[0].base_url,
        llm_provider=candidates[0].provider,
        candidates=candidates,
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
    )


def _context_profile() -> LLMContextProfile:
    return LLMContextProfile(
        mode="window",
        budget=LLMContextBudget(
            max_input_tokens=200,
            output_reserve_tokens=2,
            reasoning_reserve_tokens=0,
            safety_buffer_tokens=1,
            active_window_tokens=160,
            memory_tokens=10,
            rag_tokens=10,
            tool_result_tokens=8,
        ),
        retrieval=LLMContextRetrievalPolicy(mode="off", rerank=False),
        compaction="auto",
        cache="auto",
    )


@pytest.mark.asyncio
async def test_first_token_timeout_after_post_never_replays(
    openai_api: OpenAIEmulator, unique_id: str
) -> None:
    primary_model = f"primary-slow-{unique_id}"
    fallback_model = f"fallback-fast-{unique_id}"
    openai_api.models.update(
        {
            primary_model: sse_text(
                "too-late",
                delay_before_first_chunk=2.0,
            ),
            fallback_model: sse_text("fallback-ok"),
        }
    )
    client = _client_for(
        [
            _candidate(primary_model, base_url=openai_api.base_url),
            _candidate(fallback_model, base_url=openai_api.base_url),
        ],
    )

    with pytest.raises(TimeoutError):
        _ = await client.chat([text_message("hello")])
    assert [request.model for request in openai_api.requests] == [primary_model]


@pytest.mark.asyncio
async def test_chat_model_override_uses_requested_model_for_single_call(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "override-model": sse_text("override-ok"),
        }
    )
    client = _client_for(
        [
            _candidate("primary-model", base_url=openai_api.base_url),
            _candidate("fallback-model", base_url=openai_api.base_url),
        ],
    )

    message = await client.chat([text_message("hello")], model="override-model")

    assert get_message_text(message) == "override-ok"
    assert [request.model for request in openai_api.requests] == ["override-model"]
    assert client.model == "primary-model"


@pytest.mark.asyncio
async def test_stream_status_metadata_uses_resolved_candidate_model_provider_and_source(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "primary-refused": json_reply(429, {"error": "boom"}),
            "fallback-fast": sse_text("fallback-ok"),
        }
    )
    client = _client_for(
        [
            _candidate("primary-refused", base_url=openai_api.base_url, source="primary-source"),
            _candidate("fallback-fast", base_url=openai_api.base_url, source="fallback-source"),
        ],
    )

    events: list[StreamEvent] = []
    async for event in client.stream([text_message("hello")]):
        events.append(event)

    status_events = [event for event in events if isinstance(event, TaskStatusUpdateEvent)]
    final_metadata = status_events[-1].status.message.metadata
    assert final_metadata["model"] == "fallback-fast"
    assert final_metadata["provider"] == "openai"
    assert final_metadata["source"] == "fallback-source"


@pytest.mark.asyncio
async def test_stream_context_layer_clamps_to_candidate_context_length_and_reports_metadata(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "small-context": sse_text("ok"),
        }
    )
    client = _client_for(
        [
            _candidate(
                "small-context",
                base_url=openai_api.base_url,
                context_length=32,
            ),
        ],
    )
    messages = [
        Message(
            message_id="system-message",
            role=ROLE_USER,
            parts=[Part(text="strict rules")],
            metadata={"system": True},
        ),
        text_message(" ".join(f"old{i}" for i in range(160))),
        text_message("current"),
    ]

    events: list[StreamEvent] = []
    async for event in client.stream(messages, llm_context=_context_profile()):
        events.append(event)

    body_messages = openai_api.requests[0].body["messages"]
    assert body_messages == [
        {"role": "system", "content": "strict rules"},
        {"role": "user", "content": "current"},
    ]
    status_events = [event for event in events if isinstance(event, TaskStatusUpdateEvent)]
    final_metadata = status_events[-1].status.message.metadata
    llm_context = require_json_object(
        mapping_from_struct(final_metadata)["llm_context"], "llm_context"
    )
    usage = require_json_object(llm_context["usage"], "llm_context.usage")
    assert usage["max_input_tokens"] == 32
    assert usage["model_context_length"] == 32


@pytest.fixture
async def managed_rate() -> AsyncIterator[None]:
    quote = await ExchangeRate.record(
        base_currency="USD", quote_currency="RUB", rate=92.1234, effective_on=utcnow().date(),
    )
    try:
        yield
    finally:
        _ = await quote.delete()


@pytest.mark.asyncio
async def test_unpriced_managed_fails_before_send_and_byok_never_uses_paid_fallback(
    openai_api: OpenAIEmulator,
) -> None:
    primary = _candidate("primary", provider="openrouter", base_url=openai_api.base_url)
    openai_api.models.update({"primary": json_reply(429, {"error": "down"}), "paid": sse_text("ok")})
    unpriced = _client_for([primary])
    unpriced.billing_service = BillingService(tariff_prices={}, resource_base_prices={})
    with pytest.raises(ValueError, match="Missing USD pricing multiplier"):
        async for _ in unpriced.stream([text_message("hello")]):
            pass
    assert not openai_api.requests
    client = _client_for([
        primary,
        _candidate("paid", base_url=openai_api.base_url, source=PLATFORM_PAID_FALLBACK_SOURCE),
    ])
    client.billing.cost_origin = COST_ORIGIN_COMPANY
    assert not await client.prepare_billing()
    with pytest.raises(httpx2.HTTPStatusError):
        async for _ in client.stream([text_message("hello")]):
            pass
    assert [request.body["model"] for request in openai_api.requests] == ["primary"]


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("reason", ["paid", "unsupported", "both"])
async def test_empty_filtered_chain_must_not_restore_first_model(
    openai_api: OpenAIEmulator, stream: bool, reason: str,
) -> None:
    candidates: list[LLMCallConfig] = []
    if reason != "paid":
        candidates.append(_candidate(
            "text-only", base_url=openai_api.base_url, supported_parameters=frozenset({"temperature"}),
        ))
    if reason != "unsupported":
        candidates.append(_candidate(
            "paid", base_url=openai_api.base_url, source=PLATFORM_PAID_FALLBACK_SOURCE,
            supported_parameters=frozenset({"tools", "response_format", "json_schema"}),
        ))
    client = _client_for(candidates)
    client.billing.cost_origin = COST_ORIGIN_COMPANY
    with pytest.raises(RuntimeError, match="no eligible model"):
        if stream:
            _ = await client.chat([text_message("hello")], tools=[{"type": "function", "function": {"name": "lookup"}}])
        else:
            _ = await client.invoke([text_message("hello")], json_output=True)
    assert not openai_api.requests


@pytest.mark.asyncio
@pytest.mark.usefixtures("managed_rate")
async def test_stream_disables_openrouter_reasoning_at_generation(
    openai_api: OpenAIEmulator,
) -> None:
    model = "optional-reasoning"
    openai_api.models.update({model: sse_text("ok")})
    client = _client_for([_candidate(model, provider="openrouter", base_url=openai_api.base_url)])
    async for _ in client.stream([text_message("hello")], reasoning_effort="none"):
        pass
    body = openai_api.requests[0].body
    assert body["reasoning"] == {"enabled": False}
    assert "reasoning_effort" not in body


@pytest.mark.asyncio
@pytest.mark.usefixtures("managed_rate")
async def test_stream_context_layer_adds_openrouter_anthropic_cache_control(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "anthropic/claude-sonnet-4.5": sse_text("ok"),
        }
    )
    client = _client_for(
        [
            _candidate(
                "anthropic/claude-sonnet-4.5",
                provider="openrouter",
                base_url=openai_api.base_url,
            ),
        ],
    )
    messages = [
        Message(
            message_id="system-message",
            role=ROLE_USER,
            parts=[Part(text="stable rules")],
            metadata={"system": True},
        ),
        text_message("current"),
    ]

    events: list[StreamEvent] = []
    async for event in client.stream(messages, llm_context=_context_profile()):
        events.append(event)

    assert events
    assert openai_api.requests[0].body["cache_control"] == {"type": "ephemeral"}


@pytest.mark.asyncio
async def test_fallback_candidate_uses_its_own_full_llm_config(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "primary-refused": json_reply(429, {"error": "boom"}),
            "fallback-configured": sse_text("fallback-ok"),
        }
    )
    primary = _candidate("primary-refused", base_url=openai_api.base_url).model_copy(
        update={
            "temperature": 0.1,
            "top_p": 0.2,
            "max_tokens": 100,
            "extra_request_body": {"route": "primary"},
            "extra_request_headers": {"X-Route": "primary"},
        }
    )
    fallback = _candidate("fallback-configured", base_url=openai_api.base_url).model_copy(
        update={
            "temperature": 0.8,
            "top_p": 0.9,
            "top_k": 40,
            "max_tokens": 512,
            "frequency_penalty": 0.4,
            "presence_penalty": 0.5,
            "seed": 42,
            "reasoning_effort": "low",
            "extra_request_body": {"route": "fallback"},
            "extra_request_headers": {"X-Route": "fallback"},
        }
    )
    client = _client_for([primary, fallback])

    message = await client.chat([text_message("hello")])

    assert get_message_text(message) == "fallback-ok"
    assert [request.model for request in openai_api.requests] == [
        "primary-refused",
        "fallback-configured",
    ]
    assert openai_api.requests[0].body["temperature"] == 0.1
    assert openai_api.requests[0].body["top_p"] == 0.2
    assert openai_api.requests[0].body["max_tokens"] == 100
    assert openai_api.requests[0].body["route"] == "primary"
    assert openai_api.requests[0].headers["x-route"] == "primary"
    assert openai_api.requests[1].body["temperature"] == 0.8
    assert openai_api.requests[1].body["top_p"] == 0.9
    assert openai_api.requests[1].body["top_k"] == 40
    assert openai_api.requests[1].body["max_tokens"] == 512
    assert openai_api.requests[1].body["frequency_penalty"] == 0.4
    assert openai_api.requests[1].body["presence_penalty"] == 0.5
    assert openai_api.requests[1].body["seed"] == 42
    assert openai_api.requests[1].body["reasoning_effort"] == "low"
    assert openai_api.requests[1].body["route"] == "fallback"
    assert openai_api.requests[1].headers["x-route"] == "fallback"


@pytest.mark.asyncio
async def test_primary_extra_request_config_does_not_bleed_into_fallback(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "primary-refused": json_reply(429, {"error": "boom"}),
            "fallback-clean": sse_text("fallback-ok"),
        }
    )
    primary = _candidate("primary-refused", base_url=openai_api.base_url).model_copy(
        update={
            "extra_request_body": {"primary_only": True},
            "extra_request_headers": {"X-Primary-Only": "1"},
        }
    )
    fallback = _candidate("fallback-clean", base_url=openai_api.base_url)
    client = _client_for([primary, fallback])

    message = await client.chat([text_message("hello")])

    assert get_message_text(message) == "fallback-ok"
    assert openai_api.requests[0].body["primary_only"] is True
    assert openai_api.requests[0].headers["x-primary-only"] == "1"
    assert "primary_only" not in openai_api.requests[1].body
    assert "x-primary-only" not in openai_api.requests[1].headers


@pytest.mark.asyncio
async def test_stream_does_not_fallback_after_first_chunk_is_emitted(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "primary-breaks-after-first": sse_text("partial", end="invalid"),
            "fallback-must-not-run": sse_text("unexpected"),
        }
    )
    stream = None
    try:
        client = _client_for(
            [
                _candidate("primary-breaks-after-first", base_url=openai_api.base_url),
                _candidate("fallback-must-not-run", base_url=openai_api.base_url),
            ],
        )

        stream = client.stream([text_message("hello")])
        first_event = await stream.__anext__()
        assert isinstance(first_event, TaskArtifactUpdateEvent)

        with pytest.raises(ValueError, match="llm.stream.chunk"):
            _ = await stream.__anext__()

        assert [request.model for request in openai_api.requests] == ["primary-breaks-after-first"]
    finally:
        if stream is not None:
            with suppress(Exception):
                await stream.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("partial", [True, False])
async def test_stream_eof_without_terminal_event_never_replays(
    openai_api: OpenAIEmulator, partial: bool
) -> None:
    openai_api.models.update(
        {
            "truncated": sse_text("partial" if partial else None, end="eof"),
            "unexpected": sse_text("unexpected"),
        }
    )
    client = _client_for(
        [
            _candidate("truncated", base_url=openai_api.base_url),
            _candidate("unexpected", base_url=openai_api.base_url),
        ]
    )
    emitted = 0
    with pytest.raises(LLMStreamIncompleteError, match="llm.stream.incomplete"):
        async for event in client.stream([text_message("hello")]):
            assert isinstance(event, TaskArtifactUpdateEvent)
            emitted += 1
    assert emitted == int(partial)
    assert [request.model for request in openai_api.requests] == ["truncated"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [408, 500, 502, 503, 504])
@pytest.mark.parametrize("streaming", [True, False])
async def test_unknown_result_never_replays(
    openai_api: OpenAIEmulator, status: int, streaming: bool,
) -> None:
    openai_api.models.update({"unknown": json_reply(status, {"error": "unknown"}), "unexpected": sse_text("other")})
    client = _client_for([
        _candidate("unknown", base_url=openai_api.base_url),
        _candidate("unexpected", base_url=openai_api.base_url),
    ])
    with pytest.raises(httpx2.HTTPStatusError) as failure:
        if streaming:
            _ = await client.chat([text_message("hello")])
        else:
            _ = await client.invoke([text_message("hello")])
    assert failure.value.response.status_code == status
    assert [request.model for request in openai_api.requests] == ["unknown"]


@pytest.mark.asyncio
async def test_invalid_first_frame_never_replays(openai_api: OpenAIEmulator) -> None:
    openai_api.models.update({"invalid": sse_text(None, end="invalid"), "unexpected": sse_text("other")})
    client = _client_for([
        _candidate("invalid", base_url=openai_api.base_url),
        _candidate("unexpected", base_url=openai_api.base_url),
    ])
    with pytest.raises(ValueError, match="llm.stream.chunk"):
        _ = await client.chat([text_message("hello")])
    assert [request.model for request in openai_api.requests] == ["invalid"]


@pytest.mark.asyncio
async def test_stream_skips_candidate_that_cannot_handle_tools(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "primary-no-tools": sse_text("unexpected"),
            "fallback-with-tools": sse_text("tools-ok"),
        }
    )
    client = _client_for(
        [
            _candidate(
                "primary-no-tools",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"temperature"}),
            ),
            _candidate(
                "fallback-with-tools",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"temperature", "tools"}),
            ),
        ],
    )

    message = await client.chat(
        [text_message("hello")],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "lookup",
                    "description": "Lookup something",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
    )

    assert get_message_text(message) == "tools-ok"
    assert [request.model for request in openai_api.requests] == ["fallback-with-tools"]
    assert "tools" in openai_api.requests[0].body


@pytest.mark.asyncio
async def test_platform_free_candidate_requires_explicit_tool_support(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "free-no-metadata": sse_text("unexpected"),
            "free-with-tools": sse_text("tools-ok"),
        }
    )
    client = _client_for(
        [
            _candidate(
                "free-no-metadata",
                base_url=openai_api.base_url,
                supported_parameters=frozenset(),
                source="platform_free",
            ),
            _candidate(
                "free-with-tools",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"tools"}),
                source="platform_free",
            ),
        ],
    )

    message = await client.chat(
        [text_message("hello")],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "lookup",
                    "description": "Lookup something",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
    )

    assert get_message_text(message) == "tools-ok"
    assert [request.model for request in openai_api.requests] == ["free-with-tools"]


@pytest.mark.asyncio
async def test_platform_free_pool_raises_when_no_candidate_supports_tools(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "free-no-tools": sse_text("unexpected"),
        }
    )
    candidate = _candidate(
        "free-no-tools",
        base_url=openai_api.base_url,
        supported_parameters=frozenset({"temperature"}),
        source="platform_free",
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model=str(candidate.model),
        api_key=str(candidate.api_key),
        base_url=candidate.base_url,
        llm_provider=candidate.provider,
        candidates=[candidate],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=False,
    )

    with pytest.raises(RuntimeError, match="compatible with request parameters"):
        _ = await client.chat(
            [text_message("hello")],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "lookup",
                        "description": "Lookup something",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ],
        )

    assert openai_api.requests == []


@pytest.mark.asyncio
async def test_invoke_uses_same_ordered_candidate_fallback(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "primary-refused": json_reply(
                429,
                {"error": "primary failed"},
            ),
            "fallback-json": json_reply(
                200,
                {"choices": [{"message": {"content": "invoke-ok"}}]},
            ),
        }
    )
    client = _client_for(
        [
            _candidate("primary-refused", base_url=openai_api.base_url),
            _candidate("fallback-json", base_url=openai_api.base_url),
        ],
    )

    result = await client.invoke([text_message("hello")])

    assert result == "invoke-ok"
    assert [request.model for request in openai_api.requests] == ["primary-refused", "fallback-json"]


def test_create_transport_llm_client_builds_explicit_fallback_candidates_from_real_settings() -> (
    None
):
    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider="openrouter",
            default_strategy="configured",
            default_model="openrouter/default",
            temperature=0.2,
            max_tokens=4096,
            timeout=10.0,
            models={
                "openrouter/primary": ModelConfig(context_length=65_536),
            },
            openrouter=OpenRouterProviderConfig(
                api_key="sk-openrouter",
                base_url="https://openrouter.ai/api/v1",
                site_url="https://platform.example",
                site_name="Platform Test",
            ),
            openai=OpenAIProviderConfig(
                api_key="sk-openai",
                base_url="https://api.openai.example/v1",
            ),
            platform_free_pool=PlatformFreePoolConfig(
                enabled=True,
                first_token_timeout_seconds=12.0,
                candidate_cooldown_seconds=3.0,
            ),
        ),
    )
    try:
        set_settings(settings)
        with production_llm_env():
            client = make_test_llm_client_factory().create(
                model_name="openrouter/primary",
                fallback_models=[
                    {
                        "model": "openrouter/fallback",
                        "temperature": 0.7,
                        "extra_request_body": {"route": "openrouter-fallback"},
                    },
                    {
                        "model": "openai:gpt-4o-mini",
                        "base_url": "https://api.openai.example/v1",
                        "top_p": 0.8,
                        "extra_request_headers": {"X-Fallback": "openai"},
                    },
                ],
            )
    finally:
        set_settings(original_settings)

    assert isinstance(client, LLMClient)
    assert client.candidate_resolver is None
    assert [candidate.model for candidate in client.static_candidates] == [
        "openrouter/primary",
        "openrouter/fallback",
        "gpt-4o-mini",
    ]
    assert [candidate.provider for candidate in client.static_candidates] == [
        "openrouter",
        "openrouter",
        "openai",
    ]
    assert client.static_candidates[0].api_key == "sk-openrouter"
    assert client.static_candidates[0].context_length == 65_536
    assert client.static_candidates[1].api_key == "sk-openrouter"
    assert client.static_candidates[2].api_key == "sk-openai"
    assert client.static_candidates[1].temperature == 0.7
    assert client.static_candidates[1].extra_request_body == {"route": "openrouter-fallback"}
    assert client.static_candidates[2].base_url == "https://api.openai.example/v1"
    assert client.static_candidates[2].top_p == 0.8
    assert client.static_candidates[2].extra_request_headers == {"X-Fallback": "openai"}
    assert client.first_token_timeout == 12.0
    assert client.candidate_cooldown_seconds == 3.0


def test_create_transport_llm_client_without_model_uses_platform_default_pool_in_same_client() -> (
    None
):
    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider="openrouter",
            default_strategy="platform_free_pool",
            default_model="configured/default",
            temperature=0.2,
            timeout=10.0,
            openrouter=OpenRouterProviderConfig(
                api_key="sk-openrouter",
                base_url="https://openrouter.ai/api/v1",
                site_url="https://platform.example",
                site_name="Platform Test",
            ),
            platform_free_pool=PlatformFreePoolConfig(
                enabled=True,
                paid_fallback=PlatformFreePoolPaidFallbackConfig(
                    provider="openrouter",
                    model="qwen/qwen-2.5-7b-instruct",
                ),
                first_token_timeout_seconds=9.0,
                candidate_cooldown_seconds=4.0,
            ),
        ),
    )
    try:
        set_settings(settings)
        with production_llm_env():
            client = make_test_llm_client_factory().create()
    finally:
        set_settings(original_settings)

    assert isinstance(client, LLMClient)
    assert client.model == "qwen/qwen-2.5-7b-instruct"
    assert client.candidate_resolver is not None
    assert [candidate.source for candidate in client.static_candidates] == [
        "platform_paid_fallback"
    ]
    assert client.platform_default_free_pool is True
    assert client.platform_paid_fallback_enabled is True
    assert client.first_token_timeout == 9.0
    assert client.candidate_cooldown_seconds == 4.0


def test_create_transport_llm_client_default_pool_can_disable_paid_fallback_for_empty_balance() -> (
    None
):
    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider="openrouter",
            default_strategy="platform_free_pool",
            default_model="configured/default",
            temperature=0.2,
            timeout=10.0,
            openrouter=OpenRouterProviderConfig(
                api_key="sk-openrouter",
                base_url="https://openrouter.ai/api/v1",
                site_url="https://platform.example",
                site_name="Platform Test",
            ),
            platform_free_pool=PlatformFreePoolConfig(
                enabled=True,
                paid_fallback=PlatformFreePoolPaidFallbackConfig(
                    provider="openrouter",
                    model="qwen/qwen-2.5-7b-instruct",
                ),
            ),
        ),
    )
    try:
        set_settings(settings)
        with production_llm_env():
            client = make_test_llm_client_factory().create(allow_platform_paid_fallback=False)
    finally:
        set_settings(original_settings)

    assert isinstance(client, LLMClient)
    assert client.platform_default_free_pool is True
    assert client.platform_paid_fallback_enabled is False
    assert client.static_candidates == ()


def test_linnex_llm_provider_uses_dynamic_pool_independent_of_default_strategy() -> None:
    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider="openai",
            default_strategy="configured",
            default_model="configured/default",
            temperature=0.2,
            timeout=10.0,
            openrouter=OpenRouterProviderConfig(
                api_key="sk-openrouter",
                base_url="https://openrouter.ai/api/v1",
                site_url="https://platform.example",
                site_name="Platform Test",
            ),
            platform_free_pool=PlatformFreePoolConfig(
                enabled=True,
                paid_fallback=PlatformFreePoolPaidFallbackConfig(
                    provider="openrouter",
                    model="qwen/qwen-2.5-7b-instruct",
                ),
            ),
        ),
    )
    try:
        set_settings(settings)
        assert (
            should_use_platform_default_free_pool(
                model=LINNEX_LLM_AUTO_MODEL,
                provider=LINNEX_LLM_PROVIDER,
                api_key=None,
                base_url=None,
                folder_id=None,
                settings=settings,
            )
            is True
        )
        with production_llm_env():
            client = make_test_llm_client_factory().create(
                provider=LINNEX_LLM_PROVIDER,
                model_name=LINNEX_LLM_AUTO_MODEL,
                allow_platform_paid_fallback=False,
            )
    finally:
        set_settings(original_settings)

    assert isinstance(client, LLMClient)
    assert client.platform_default_free_pool is True
    assert client.platform_paid_fallback_enabled is False
    assert client.candidate_resolver is not None
    assert client.static_candidates == ()


def test_create_transport_llm_client_uses_linnex_default_provider_as_platform_route() -> None:
    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider=LINNEX_LLM_PROVIDER,
            default_strategy="configured",
            default_model=LINNEX_LLM_AUTO_MODEL,
            temperature=0.2,
            timeout=10.0,
            openrouter=OpenRouterProviderConfig(
                api_key="sk-openrouter",
                base_url="https://openrouter.ai/api/v1",
                site_url="https://platform.example",
                site_name="Platform Test",
            ),
            platform_free_pool=PlatformFreePoolConfig(
                enabled=True,
                paid_fallback=PlatformFreePoolPaidFallbackConfig(
                    provider="openrouter",
                    model="qwen/qwen-2.5-7b-instruct",
                ),
            ),
        ),
    )
    try:
        set_settings(settings)
        with production_llm_env():
            client = make_test_llm_client_factory().create(allow_platform_paid_fallback=False)
    finally:
        set_settings(original_settings)

    assert isinstance(client, LLMClient)
    assert client.platform_default_free_pool is True
    assert client.platform_paid_fallback_enabled is False
    assert client.candidate_resolver is not None
    assert client.static_candidates == ()


def test_linnex_llm_accepts_concrete_free_pool_model() -> None:
    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider="openrouter",
            default_strategy="configured",
            default_model="configured/default",
            openrouter=OpenRouterProviderConfig(
                api_key="sk-openrouter",
                base_url="https://openrouter.ai/api/v1",
            ),
            platform_free_pool=PlatformFreePoolConfig(enabled=True),
        ),
    )
    try:
        set_settings(settings)
        with production_llm_env():
            client = make_test_llm_client_factory().create(
                provider=LINNEX_LLM_PROVIDER,
                model_name="openrouter:qwen/qwen3-coder:free",
                allow_platform_paid_fallback=False,
            )
    finally:
        set_settings(original_settings)

    assert isinstance(client, LLMClient)
    assert client.llm_provider == "openrouter"
    assert client.model == "qwen/qwen3-coder:free"
    assert client.platform_default_free_pool is True
    assert client.platform_paid_fallback_enabled is False
    assert client.candidate_resolver is not None


def test_explicit_platform_provider_accepts_linnex_llms_fallback() -> None:
    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider="openrouter",
            default_strategy="configured",
            default_model="configured/default",
            openrouter=OpenRouterProviderConfig(
                api_key="sk-openrouter",
                base_url="https://openrouter.ai/api/v1",
            ),
            platform_free_pool=PlatformFreePoolConfig(enabled=True),
        ),
    )
    try:
        set_settings(settings)
        with production_llm_env():
            client = make_test_llm_client_factory().create(
                provider="openrouter",
                model_name="primary/model",
                fallback_models=[
                    LLMCallConfig(
                        provider=LINNEX_LLM_PROVIDER,
                        model=LINNEX_LLM_AUTO_MODEL,
                    )
                ],
            )
    finally:
        set_settings(original_settings)

    assert isinstance(client, LLMClient)
    assert client.llm_provider == "openrouter"
    assert client.model == "primary/model"
    assert client.candidate_resolver is not None


def test_platform_free_pool_provider_is_configured_with_api_keys_only() -> None:
    from core.config.llm_openai_compat import provider_is_configured_for_free_pool

    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider="linnex_llm",
            openrouter=OpenRouterProviderConfig(
                api_keys=["sk-extra"],
                base_url="https://openrouter.ai/api/v1",
            ),
            platform_free_pool=PlatformFreePoolConfig(enabled=True),
        ),
    )
    try:
        set_settings(settings)
        assert provider_is_configured_for_free_pool(settings.llm, "openrouter") is True
    finally:
        set_settings(original_settings)


def test_platform_free_pool_provider_not_configured_without_keys() -> None:
    from core.config.llm_openai_compat import provider_is_configured_for_free_pool

    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider="linnex_llm",
            openrouter=OpenRouterProviderConfig(
                base_url="https://openrouter.ai/api/v1",
            ),
            platform_free_pool=PlatformFreePoolConfig(enabled=True),
        ),
    )
    try:
        set_settings(settings)
        assert provider_is_configured_for_free_pool(settings.llm, "openrouter") is False
    finally:
        set_settings(original_settings)


def _tools_payload() -> list[JsonObject]:
    return [
        {
            "type": "function",
            "function": {
                "name": "lookup",
                "description": "Lookup something",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 402, 403, 404, 429])
async def test_stream_falls_back_before_first_chunk_on_http_status(
    openai_api: OpenAIEmulator,
    status: int,
    unique_id: str,
) -> None:
    primary_model = f"primary-fail-{status}-{unique_id}"
    fallback_model = f"fallback-fast-{status}-{unique_id}"
    openai_api.models.update(
        {
            primary_model: json_reply(
                status,
                {"error": f"http-{status}"},
            ),
            fallback_model: sse_text("fallback-ok"),
        }
    )
    client = _client_for(
        [
            _candidate(primary_model, base_url=openai_api.base_url),
            _candidate(fallback_model, base_url=openai_api.base_url),
        ],
    )
    message = await client.chat([text_message("hello")])
    assert get_message_text(message) == "fallback-ok"
    assert [request.model for request in openai_api.requests] == [
        primary_model,
        fallback_model,
    ]


@pytest.mark.asyncio
async def test_all_free_fail_then_paid_succeeds(openai_api: OpenAIEmulator, unique_id: str) -> None:
    free_model = f"free-refused-{unique_id}"
    paid_model = f"paid-ok-{unique_id}"
    openai_api.models.update(
        {
            free_model: json_reply(429, {"error": "free"}),
            paid_model: sse_text("paid-ok"),
        }
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model=free_model,
        api_key="test-key",
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(free_model, base_url=openai_api.base_url, source="platform_free"),
            _candidate(paid_model, base_url=openai_api.base_url, source="platform_paid_fallback"),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=True,
    )
    message = await client.chat([text_message("hello")])
    assert get_message_text(message) == "paid-ok"
    assert [request.model for request in openai_api.requests] == [free_model, paid_model]


@pytest.mark.asyncio
async def test_all_free_and_paid_fail_raises_last_http_error(
    openai_api: OpenAIEmulator, unique_id: str
) -> None:
    free_model = f"free-refused-{unique_id}"
    paid_model = f"paid-refused-{unique_id}"
    openai_api.models.update(
        {
            free_model: json_reply(429, {"error": "free"}),
            paid_model: json_reply(429, {"error": "paid"}),
        }
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model=free_model,
        api_key="test-key",
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(free_model, base_url=openai_api.base_url, source="platform_free"),
            _candidate(paid_model, base_url=openai_api.base_url, source="platform_paid_fallback"),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=True,
    )
    with pytest.raises(httpx2.HTTPStatusError):
        _ = await client.chat([text_message("hello")])
    assert [request.model for request in openai_api.requests] == [free_model, paid_model]


@pytest.mark.asyncio
async def test_platform_free_pool_raises_when_no_candidate_supports_files(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update({"free-text": sse_text("unexpected")})
    candidate = _candidate(
        "free-text",
        base_url=openai_api.base_url,
        supported_parameters=frozenset({"temperature"}),
        source="platform_free",
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model=str(candidate.model),
        api_key=str(candidate.api_key),
        base_url=candidate.base_url,
        llm_provider=candidate.provider,
        candidates=[candidate],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=False,
    )
    with pytest.raises(RuntimeError, match="compatible with request parameters"):
        _ = await client.chat(
            [
                Message(
                    message_id="file-msg",
                    role=ROLE_USER,
                    parts=[
                        Part(raw=b"image", filename="image.png", media_type="image/png"),
                    ],
                )
            ]
        )
    assert openai_api.requests == []


@pytest.mark.asyncio
async def test_platform_free_pool_raises_when_no_candidate_supports_response_format(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update({"free-text": sse_text("unexpected")})
    candidate = _candidate(
        "free-text",
        base_url=openai_api.base_url,
        supported_parameters=frozenset({"temperature"}),
        source="platform_free",
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model=str(candidate.model),
        api_key=str(candidate.api_key),
        base_url=candidate.base_url,
        llm_provider=candidate.provider,
        candidates=[candidate],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=False,
    )
    with pytest.raises(RuntimeError, match="compatible with request parameters"):
        async for _event in client.stream(
            [text_message("hello")],
            response_format={"type": "json_object"},
        ):
            raise AssertionError("stream must not yield")
    assert openai_api.requests == []


@pytest.mark.asyncio
async def test_paid_fallback_used_when_free_has_no_tools(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "free-no-tools": sse_text("unexpected"),
            "paid-tools": sse_text("paid-tools-ok"),
        }
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model="free-no-tools",
        api_key="test-key",
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(
                "free-no-tools",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"temperature"}),
                source="platform_free",
            ),
            _candidate(
                "paid-tools",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"tools"}),
                source="platform_paid_fallback",
            ),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=True,
    )
    message = await client.chat([text_message("hello")], tools=_tools_payload())
    assert get_message_text(message) == "paid-tools-ok"
    assert [request.model for request in openai_api.requests] == ["paid-tools"]


@pytest.mark.asyncio
async def test_paid_without_tools_does_not_guess(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "free-no-tools": sse_text("unexpected"),
            "paid-no-tools": sse_text("unexpected-paid"),
        }
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model="free-no-tools",
        api_key="test-key",
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(
                "free-no-tools",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"temperature"}),
                source="platform_free",
            ),
            _candidate(
                "paid-no-tools",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"temperature"}),
                source="platform_paid_fallback",
            ),
        ],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=True,
    )
    with pytest.raises(RuntimeError, match="compatible with request parameters"):
        _ = await client.chat([text_message("hello")], tools=_tools_payload())
    assert openai_api.requests == []


@pytest.mark.asyncio
async def test_authored_fallback_used_when_free_has_no_tools(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "free-no-tools": sse_text("unexpected"),
            "authored-tools": sse_text("authored-ok"),
        }
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model="free-no-tools",
        api_key="test-key",
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(
                "free-no-tools",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"temperature"}),
                source="platform_free",
            ),
            _candidate(
                "authored-tools",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"tools"}),
                source="fallback",
            ),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=False,
    )
    message = await client.chat([text_message("hello")], tools=_tools_payload())
    assert get_message_text(message) == "authored-ok"
    assert [request.model for request in openai_api.requests] == ["authored-tools"]


@pytest.mark.asyncio
@pytest.mark.parametrize("metadata", ["unknown", "text_only", "tools"])
async def test_explicit_byok_uses_only_compatible_or_unknown_parameters(
    openai_api: OpenAIEmulator, metadata: str,
) -> None:
    supported = {"unknown": _NO_PARAMETERS, "text_only": frozenset({"temperature"}), "tools": frozenset({"tools"})}
    openai_api.models.update({"byok": sse_text("byok-ok")})
    client = _client_for([
        _candidate("byok", base_url=openai_api.base_url, supported_parameters=supported[metadata], source="explicit"),
    ])
    client.billing.cost_origin = COST_ORIGIN_COMPANY
    if metadata == "text_only":
        with pytest.raises(RuntimeError, match="no eligible model"):
            _ = await client.chat([text_message("hello")], tools=_tools_payload())
        assert not openai_api.requests
        return
    message = await client.chat([text_message("hello")], tools=_tools_payload())
    assert get_message_text(message) == "byok-ok"
    assert [request.model for request in openai_api.requests] == ["byok"]
    assert openai_api.requests[0].body["tools"] == _tools_payload()


@pytest.mark.asyncio
async def test_empty_candidates_platform_pool_without_paid_raises() -> None:
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model="unused",
        api_key="test-key",
        base_url="https://example.invalid/v1",
        llm_provider="openai",
        candidates=[],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=False,
    )
    with pytest.raises(RuntimeError, match="no available free models"):
        _ = await client.chat([text_message("hello")])


@pytest.mark.asyncio
async def test_filter_then_cap_keeps_tool_capable_platform_free_beyond_global_rank(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "no-tools-0": sse_text("unexpected-0"),
            "no-tools-1": sse_text("unexpected-1"),
            "tools-late": sse_text("tools-ok"),
        }
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model="no-tools-0",
        api_key="test-key",
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(
                "no-tools-0",
                base_url=openai_api.base_url,
                supported_parameters=frozenset(),
                source="platform_free",
            ),
            _candidate(
                "no-tools-1",
                base_url=openai_api.base_url,
                supported_parameters=frozenset(),
                source="platform_free",
            ),
            _candidate(
                "tools-late",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"tools"}),
                source="platform_free",
            ),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        max_candidates_total=2,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=False,
    )
    message = await client.chat([text_message("hello")], tools=_tools_payload())
    assert get_message_text(message) == "tools-ok"
    assert [request.model for request in openai_api.requests] == ["tools-late"]


@pytest.mark.asyncio
async def test_filter_then_cap_keeps_file_capable_platform_free_beyond_global_rank(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "text-0": sse_text("unexpected-0"),
            "text-1": sse_text("unexpected-1"),
            "vision-late": sse_text("vision-ok"),
        }
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model="text-0",
        api_key="test-key",
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(
                "text-0",
                base_url=openai_api.base_url,
                source="platform_free",
            ),
            _candidate(
                "text-1",
                base_url=openai_api.base_url,
                source="platform_free",
            ),
            _candidate(
                "vision-late",
                base_url=openai_api.base_url,
                source="platform_free",
                input_modalities=frozenset({"text", "image"}),
            ),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        max_candidates_total=2,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=False,
    )
    message = await client.chat(
        [
            Message(
                message_id="file-msg",
                role=ROLE_USER,
                parts=[
                    Part(raw=b"image", filename="image.png", media_type="image/png"),
                ],
            )
        ]
    )
    assert get_message_text(message) == "vision-ok"
    assert [request.model for request in openai_api.requests] == ["vision-late"]


@pytest.mark.asyncio
async def test_filter_then_cap_keeps_json_capable_platform_free_beyond_global_rank(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "plain-0": sse_text("unexpected-0"),
            "plain-1": sse_text("unexpected-1"),
            "json-late": sse_text("json-ok"),
        }
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model="plain-0",
        api_key="test-key",
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(
                "plain-0",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"temperature"}),
                source="platform_free",
            ),
            _candidate(
                "plain-1",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"temperature"}),
                source="platform_free",
            ),
            _candidate(
                "json-late",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"json_schema"}),
                source="platform_free",
            ),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        max_candidates_total=2,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=False,
    )
    message_events: list[object] = []
    async for event in client.stream(
        [text_message("hello")],
        response_format={"type": "json_object"},
    ):
        message_events.append(event)
    assert message_events
    assert [request.model for request in openai_api.requests] == ["json-late"]


@pytest.mark.asyncio
async def test_filter_then_cap_limits_matching_platform_free_candidates(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "tools-0": json_reply(429, {"error": "0"}),
            "tools-1": json_reply(429, {"error": "1"}),
            "tools-2": sse_text("should-not-run"),
            "paid": sse_text("paid-ok"),
        }
    )
    client = LLMClient(
        billing_service=make_test_billing_service(),
        cooldowns=make_test_cooldowns(),
        model="tools-0",
        api_key="test-key",
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(
                "tools-0",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"tools"}),
                source="platform_free",
            ),
            _candidate(
                "tools-1",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"tools"}),
                source="platform_free",
            ),
            _candidate(
                "tools-2",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"tools"}),
                source="platform_free",
            ),
            _candidate(
                "paid",
                base_url=openai_api.base_url,
                supported_parameters=frozenset({"tools"}),
                source="platform_paid_fallback",
            ),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        max_candidates_total=2,
        platform_default_free_pool=True,
        platform_paid_fallback_enabled=True,
    )
    message = await client.chat([text_message("hello")], tools=_tools_payload())
    assert get_message_text(message) == "paid-ok"
    assert [request.model for request in openai_api.requests] == ["tools-0", "tools-1", "paid"]


@pytest.mark.asyncio
async def test_stream_uses_redis_cooldown_and_retry_after(
    openai_api: OpenAIEmulator, unique_id: str
) -> None:
    from core.ai.provider_error import AIProviderErrorClass
    from core.clients.llm.candidate_cooldown import (
        cooldown_redis_key,
        parse_candidate_cooldown_payload,
    )
    from core.clients.redis_client import RedisClient

    fail_model = f"fail-429-{unique_id}"
    ok_model = f"ok-{unique_id}"
    redis = RedisClient(get_settings().database.redis_url)
    openai_api.models.update(
        {
            fail_model: rate_limited(30),
            ok_model: sse_text("ok"),
        }
    )
    fail_on_server = _candidate(fail_model, base_url=openai_api.base_url)
    ok_on_server = _candidate(ok_model, base_url=openai_api.base_url)
    try:
        client = LLMClient(
            billing_service=make_test_billing_service(),
            cooldowns=make_test_cooldowns(),
            model=fail_model,
            api_key="test-key",
            base_url=openai_api.base_url,
            llm_provider="openai",
            candidates=[fail_on_server, ok_on_server],
            first_token_timeout=0.5,
            candidate_cooldown_seconds=5.0,
            timeout=5.0,
        )
        message = await client.chat([text_message("hello")])
        assert get_message_text(message) == "ok"
        ttl = await redis.ttl(cooldown_redis_key(fail_on_server))
        assert 20 <= ttl <= 30
        raw_cooldown = await redis.get(cooldown_redis_key(fail_on_server))
        assert raw_cooldown is not None
        record = parse_candidate_cooldown_payload(raw_cooldown)
        assert record.error_class == AIProviderErrorClass.RATE_LIMITED
        assert record.http_status == 429
        with pytest.raises(RuntimeError, match="no eligible model"):
            _ = await _client_for([fail_on_server]).chat([text_message("hello")])
        second = await client.chat([text_message("hello")])
        assert get_message_text(second) == "ok"
        assert [request.model for request in openai_api.requests] == [
            fail_model,
            ok_model,
            ok_model,
        ]
    finally:
        _ = await redis.delete(cooldown_redis_key(fail_on_server))


@pytest.mark.asyncio
async def test_stream_uses_redis_cooldown_and_http_date_retry_after(
    openai_api: OpenAIEmulator, unique_id: str
) -> None:
    from core.clients.llm.candidate_cooldown import cooldown_redis_key
    from core.clients.redis_client import RedisClient

    fail_model = f"fail-429-date-{unique_id}"
    ok_model = f"ok-date-{unique_id}"
    redis = RedisClient(get_settings().database.redis_url)
    openai_api.models.update(
        {
            fail_model: rate_limited(30, http_date=True),
            ok_model: sse_text("ok"),
        }
    )
    fail_on_server = _candidate(fail_model, base_url=openai_api.base_url)
    ok_on_server = _candidate(ok_model, base_url=openai_api.base_url)
    try:
        client = LLMClient(
            billing_service=make_test_billing_service(),
            cooldowns=make_test_cooldowns(),
            model=fail_model,
            api_key="test-key",
            base_url=openai_api.base_url,
            llm_provider="openai",
            candidates=[fail_on_server, ok_on_server],
            first_token_timeout=0.5,
            candidate_cooldown_seconds=5.0,
            timeout=5.0,
        )
        message = await client.chat([text_message("hello")])
        assert get_message_text(message) == "ok"
        ttl = await redis.ttl(cooldown_redis_key(fail_on_server))
        assert 20 <= ttl <= 30
        second = await client.chat([text_message("hello")])
        assert get_message_text(second) == "ok"
        assert [request.model for request in openai_api.requests] == [
            fail_model,
            ok_model,
            ok_model,
        ]
    finally:
        _ = await redis.delete(cooldown_redis_key(fail_on_server))
