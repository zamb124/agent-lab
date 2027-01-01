"""Интеграционное покрытие fallback кандидатов LLMClient.

Эти тесты намеренно проходят через реальный путь httpx2/OpenAI-compatible.
Каждый тест получает собственный маршрут общего HTTP-эмулятора.

Короткие first_token_timeout используются только там, где таймаут ДОЛЖЕН
сработать (проверка запрета повтора) — parallel-safe под xdist без сериализации.
"""

from __future__ import annotations

import asyncio
from contextlib import aclosing, suppress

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

from core.a2a.artifact_accumulator import ArtifactAccumulator
from core.a2a.codec import mapping_from_struct
from core.ai.free_pool import PlatformFreeModelRecord
from core.ai.llm_config import LLMCallConfig, router_connection_id
from core.ai.models import AIModelRecord
from core.ai.providers import LINNEX_LLM_FREE_MODEL, LINNEX_LLM_PROVIDER, AICapability
from core.billing.service import COST_ORIGIN_COMPANY
from core.clients.llm.candidates import FreeCandidate
from core.clients.llm.client import LLMClient
from core.clients.llm.errors import (
    STREAM_IDLE_TIMEOUT_SECONDS,
    LLMOutputLimitError,
    LLMStreamIdleTimeoutError,
    LLMStreamIncompleteError,
    LLMStreamUserCancelledError,
)
from core.clients.llm.messages import StreamEvent
from core.clients.llm.platform_pool import PoolCandidate
from core.config import BaseSettings, get_settings, set_settings
from core.config.models import (
    LLMConfig,
    ModelConfig,
    OpenAIProviderConfig,
    OpenRouterProviderConfig,
    PlatformFreePoolConfig,
)
from core.llm_context import (
    LLMContextBudget,
    LLMContextBudgetError,
    LLMContextProfile,
    LLMContextRetrievalPolicy,
    LLMContextUsage,
    TiktokenTokenCounter,
)
from core.llm_context.dialogue import DialogueWindow
from core.llm_context.history import SummaryRequest
from core.text_transforms.service import TextSummarySession
from core.types import JsonObject, require_json_object
from tests.fixtures.llm_runtime import (
    make_test_cooldowns,
    make_test_llm_client_factory,
    production_llm_env,
)
from tests.fixtures.messages import text_message
from tests.fixtures.openai_emulator import (
    OpenAIEmulator,
    json_reply,
    rate_limited,
    router_refusal,
    sse_text,
)
from tests.fixtures.platform_redis_stores import FreeCatalog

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
    candidate = (
        FreeCandidate(provider=provider, model=model)
        if source == "platform_free"
        else LLMCallConfig(provider=provider, model=model, source=source)
    ).with_connection(router_connection_id(provider, "test-key"), base_url=base_url)
    return candidate.model_copy(update={
        "supported_parameters": supported_parameters, "input_modalities": input_modalities,
        "output_modalities": frozenset({"text"}), "context_length": context_length,
    })


def _client_for(candidates: list[LLMCallConfig], *, timeout: float = 5.0) -> LLMClient:
    primary = candidates[0]
    assert primary.model is not None
    return LLMClient(
        cooldowns=make_test_cooldowns(),
        model=primary.model,
        connection_id=primary.connection_id,
        base_url=candidates[0].base_url,
        llm_provider=candidates[0].provider,
        candidates=candidates,
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=timeout,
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
        _ = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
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

    message = await client.chat([text_message("hello")], model="override-model", flow_turn=openai_api.turn())

    assert get_message_text(message) == "override-ok"
    assert [request.model for request in openai_api.requests] == ["override-model"]
    assert client.model == "primary-model"


@pytest.mark.asyncio
async def test_stream_status_metadata_uses_resolved_candidate_model_provider_and_source(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "primary-refused": rate_limited(5),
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
    async for event in client.stream([text_message("hello")], flow_turn=openai_api.turn()):
        events.append(event)

    first = events[0]
    assert isinstance(first, TaskArtifactUpdateEvent)
    assert mapping_from_struct(first.artifact.metadata) == {"model": "fallback-fast", "provider": "openai"}
    status_events = [event for event in events if isinstance(event, TaskStatusUpdateEvent)]
    final_metadata = status_events[-1].status.message.metadata
    assert final_metadata["model"] == "fallback-fast"
    assert final_metadata["provider"] == "openai"
    assert final_metadata["source"] == "fallback-source"


@pytest.mark.asyncio
async def test_paused_consumer_never_triggers_provider_idle_timeout(openai_api: OpenAIEmulator) -> None:
    model = "paused-consumer"
    parts = tuple(f"{i}🌍" for i in range(256))
    openai_api.models[model] = sse_text(
        "!", preceding_deltas=tuple({"content": part} for part in parts), delay_after_deltas=1,
    )
    client = _client_for([_candidate(model, base_url=openai_api.base_url)])
    async with aclosing(client.stream([text_message("hello")], flow_turn=openai_api.turn())) as stream:
        first = await anext(stream)
        assert isinstance(first, TaskArtifactUpdateEvent)
        assert first.artifact.parts[0].text == parts[0]
        # Saturate the real queue for longer than the provider silence limit.
        await asyncio.sleep(STREAM_IDLE_TIMEOUT_SECONDS + 1.25)
        events = [first, *[event async for event in stream]]
    assert isinstance(events[-1], TaskStatusUpdateEvent)
    assert "".join(
        event.artifact.parts[0].text for event in events if isinstance(event, TaskArtifactUpdateEvent)
    ) == "".join(parts) + "!"
    assert [request.model for request in openai_api.requests] == [model]


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [True, False], ids=["user-cancel", "network-idle"])
async def test_stalled_stream_terminates_without_replay(openai_api: OpenAIEmulator, cancel: bool) -> None:
    model = "paused-provider"
    openai_api.models[model] = sse_text(
        "late", preceding_deltas=({"content": "partial"},), delay_after_deltas=STREAM_IDLE_TIMEOUT_SECONDS + 2,
    )
    client = _client_for(
        [_candidate(name, base_url=openai_api.base_url) for name in (model, "other")],
        timeout=STREAM_IDLE_TIMEOUT_SECONDS + 5,
    )

    async def poll() -> bool:
        return cancel

    async with aclosing(client.stream(
        [text_message("hello")], flow_turn=openai_api.turn(), stream_cancel_poll=poll if cancel else None,
    )) as stream:
        first = await anext(stream)
        assert isinstance(first, TaskArtifactUpdateEvent)
        assert first.artifact.parts[0].text == "partial"
        with pytest.raises(LLMStreamUserCancelledError if cancel else LLMStreamIdleTimeoutError) as raised:
            _ = await anext(stream)
        if isinstance(raised.value, LLMStreamIdleTimeoutError):
            assert raised.value.chunks_received == 1
            assert raised.value.idle_seconds == STREAM_IDLE_TIMEOUT_SECONDS
    assert [request.model for request in openai_api.requests] == [model]


@pytest.mark.asyncio
async def test_auto_identity_survives_reasoning_and_response_appends(openai_api: OpenAIEmulator) -> None:
    model = "auto-chosen"
    openai_api.models[model] = sse_text(
        "world",
        preceding_deltas=({"reasoning": "step"}, {"reasoning": " two"}, {"content": "hello "}),
    )
    client = _client_for([_candidate(model, base_url=openai_api.base_url, source="platform_free")])
    identity = {"model": model, "provider": "openai"}
    accumulator = ArtifactAccumulator()
    chunks: list[tuple[str, bool]] = []
    async for event in client.stream([text_message("hello")], flow_turn=openai_api.turn()):
        if isinstance(event, TaskArtifactUpdateEvent):
            accumulator.apply(event)
            chunks.append((event.artifact.name, event.artifact.HasField("metadata")))

    assert chunks == [("reasoning", True), ("reasoning", False), ("response", True), ("response", False)]
    assert {artifact.name: mapping_from_struct(artifact.metadata) for artifact in accumulator.artifacts()} == {
        "reasoning": identity,
        "response": identity,
    }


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
    async for event in client.stream(messages, llm_context=_context_profile(), flow_turn=openai_api.turn()):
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


@pytest.mark.asyncio
async def test_unpriced_managed_and_refused_byok_never_switch_on_error(
    openai_api: OpenAIEmulator,
) -> None:
    primary = _candidate("primary", provider="openrouter", base_url=openai_api.base_url)
    openai_api.models["primary"] = json_reply(422, {"error": {"code": "pricing_unavailable"}})
    with pytest.raises(httpx2.HTTPStatusError) as error:
        _ = await _client_for([primary]).chat([text_message("hello")], flow_turn=openai_api.turn())
    assert error.value.response.status_code == 422
    assert [r.route.cost_origin for r in openai_api.requests] == ["platform"]
    openai_api.models["primary"] = rate_limited(5)
    client = _client_for([primary])
    client.billing.cost_origin = COST_ORIGIN_COMPANY
    with pytest.raises(httpx2.HTTPStatusError):
        async for _ in client.stream([text_message("hello")], flow_turn=openai_api.turn()):
            pass
    assert [(r.model, r.route.cost_origin) for r in openai_api.requests] == [("primary", "platform"), ("primary", "company")]


@pytest.mark.asyncio
@pytest.mark.parametrize("tools", [True, False])
async def test_empty_filtered_chain_must_not_restore_first_model(
    openai_api: OpenAIEmulator, tools: bool,
) -> None:
    client = _client_for([_candidate(
        "text-only", base_url=openai_api.base_url, supported_parameters=frozenset({"temperature"}),
    )])
    client.billing.cost_origin = COST_ORIGIN_COMPANY
    with pytest.raises(RuntimeError, match="no eligible model"):
        async for _ in client.stream(
            [text_message("hello")],
            tools=[{"type": "function", "function": {"name": "lookup"}}] if tools else None,
            response_format=None if tools else {"type": "json_object"},
            flow_turn=openai_api.turn(),
        ):
            pass
    assert not openai_api.requests


@pytest.mark.asyncio
@pytest.mark.usefixtures("usd_rub_rate")
async def test_stream_disables_openrouter_reasoning_at_generation(
    openai_api: OpenAIEmulator,
) -> None:
    model = "optional-reasoning"
    openai_api.models.update({model: sse_text("ok")})
    client = _client_for([_candidate(model, provider="openrouter", base_url=openai_api.base_url)])
    async for _ in client.stream([text_message("hello")], reasoning_effort="none", flow_turn=openai_api.turn()):
        pass
    body = openai_api.requests[0].body
    assert body["reasoning"] == {"enabled": False}
    assert "reasoning_effort" not in body


@pytest.mark.asyncio
@pytest.mark.usefixtures("usd_rub_rate")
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
    async for event in client.stream(messages, llm_context=_context_profile(), flow_turn=openai_api.turn()):
        events.append(event)

    assert events
    assert openai_api.requests[0].body["cache_control"] == {"type": "ephemeral"}


@pytest.mark.asyncio
async def test_fallback_candidate_uses_its_own_full_llm_config(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "primary-refused": rate_limited(5),
            "fallback-configured": sse_text("fallback-ok"),
        }
    )
    primary = _candidate("primary-refused", base_url=openai_api.base_url).model_copy(
        update={
            "temperature": 0.1,
            "top_p": 0.2,
            "max_tokens": 100,
            "extra_request_body": {"route": "primary"},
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
        }
    )
    client = _client_for([primary, fallback])

    message = await client.chat([text_message("hello")], flow_turn=openai_api.turn())

    assert get_message_text(message) == "fallback-ok"
    assert [request.model for request in openai_api.requests] == [
        "primary-refused",
        "fallback-configured",
    ]
    assert openai_api.requests[0].body["temperature"] == 0.1
    assert openai_api.requests[0].body["top_p"] == 0.2
    assert openai_api.requests[0].body["max_tokens"] == 100
    assert openai_api.requests[0].body["route"] == "primary"
    assert "x-route" not in openai_api.requests[0].headers
    assert openai_api.requests[1].body["temperature"] == 0.8
    assert openai_api.requests[1].body["top_p"] == 0.9
    assert openai_api.requests[1].body["top_k"] == 40
    assert openai_api.requests[1].body["max_tokens"] == 512
    assert openai_api.requests[1].body["frequency_penalty"] == 0.4
    assert openai_api.requests[1].body["presence_penalty"] == 0.5
    assert openai_api.requests[1].body["seed"] == 42
    assert openai_api.requests[1].body["reasoning_effort"] == "low"
    assert openai_api.requests[1].body["route"] == "fallback"
    assert "x-route" not in openai_api.requests[1].headers


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["model", "models", "fallback_models", "messages", "stream", "stream_options", "provider"])
async def test_extensions_cannot_override_the_signed_turn(openai_api: OpenAIEmulator, field: str) -> None:
    client = _client_for([_candidate(name, base_url=openai_api.base_url) for name in ("first", "second")])
    with pytest.raises(ValueError, match="cannot override routing"):
        _ = await client.chat([text_message("hello")], flow_turn=openai_api.turn(), extra_body={field: "other"})
    assert not openai_api.requests


@pytest.mark.asyncio
@pytest.mark.parametrize("dynamic", [False, True])
async def test_primary_extra_request_config_does_not_bleed_into_fallback(
    openai_api: OpenAIEmulator, dynamic: bool,
) -> None:
    openai_api.models.update(
        {
            "primary-refused": rate_limited(5),
            "fallback-clean": sse_text("fallback-ok"),
        }
    )
    primary = _candidate("primary-refused", base_url=openai_api.base_url).model_copy(
        update={
            "extra_request_body": {"primary_only": True},
        }
    )
    fallback = _candidate("fallback-clean", base_url=openai_api.base_url)

    async def resolve() -> list[LLMCallConfig]:
        return [primary, fallback]

    client = LLMClient(
        model="primary-refused", llm_provider="openai", base_url=openai_api.base_url,
        connection_id=primary.connection_id, cooldowns=make_test_cooldowns(), candidate_cooldown_seconds=0,
        candidates=[primary, fallback], candidate_resolver=resolve if dynamic else None,
        extra_request_body=primary.extra_request_body, context_length=65536,
    )
    selected = await client._resolve_candidates(
        openai_messages=[], tools=None, response_format=None, extra_body=None,
    )
    assert selected[1].context_length is None and selected[1].extra_request_body is None

    message = await client.chat([text_message("hello")], flow_turn=openai_api.turn())

    assert get_message_text(message) == "fallback-ok"
    assert openai_api.requests[0].body["primary_only"] is True
    assert "x-primary-only" not in openai_api.requests[0].headers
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

        stream = client.stream([text_message("hello")], flow_turn=openai_api.turn())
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
        async for event in client.stream([text_message("hello")], flow_turn=openai_api.turn()):
            assert isinstance(event, TaskArtifactUpdateEvent)
            emitted += 1
    assert emitted == int(partial)
    assert [request.model for request in openai_api.requests] == ["truncated"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 402, 403, 404, 408, 429, 500, 502, 503, 504])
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
            async for _ in client.stream([text_message("hello")], flow_turn=openai_api.turn()):
                pass
        else:
            _ = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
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
        _ = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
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
        flow_turn=openai_api.turn(),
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
        flow_turn=openai_api.turn(),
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
        cooldowns=make_test_cooldowns(),
        model=str(candidate.model),
        connection_id=candidate.connection_id,
        base_url=candidate.base_url,
        llm_provider=candidate.provider,
        candidates=[candidate],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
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
            flow_turn=openai_api.turn(),
        )

    assert openai_api.requests == []


@pytest.mark.asyncio
async def test_chat_uses_same_ordered_candidate_fallback(
    openai_api: OpenAIEmulator,
) -> None:
    openai_api.models.update(
        {
            "primary-refused": rate_limited(5),
            "fallback-chat": sse_text("chat-ok"),
        }
    )
    client = _client_for(
        [
            _candidate("primary-refused", base_url=openai_api.base_url),
            _candidate("fallback-chat", base_url=openai_api.base_url),
        ],
    )

    result = await client.chat([text_message("hello")], flow_turn=openai_api.turn())

    assert [request.route.attempt for request in openai_api.requests] == [0, 1]
    assert get_message_text(result) == "chat-ok"
    assert [request.model for request in openai_api.requests] == ["primary-refused", "fallback-chat"]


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
                provider="openrouter",
                model_name="openrouter/primary",
                fallback_models=[
                    {
                        "provider": "openrouter",
                        "model": "openrouter/fallback",
                        "temperature": 0.7,
                        "extra_request_body": {"route": "openrouter-fallback"},
                    },
                    {
                        "provider": "openai",
                        "model": "gpt-4o-mini",
                        "top_p": 0.8,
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
    assert "api_key" not in client.static_candidates[0].model_dump()
    assert client.static_candidates[0].connection_id == router_connection_id("openrouter", "sk-openrouter")
    assert client.static_candidates[0].context_length == 65_536
    assert "api_key" not in client.static_candidates[1].model_dump()
    assert client.static_candidates[1].connection_id == router_connection_id("openrouter", "sk-openrouter")
    assert "api_key" not in client.static_candidates[2].model_dump()
    assert client.static_candidates[2].connection_id == router_connection_id("openai", "sk-openai")
    assert client.static_candidates[1].temperature == 0.7
    assert client.static_candidates[1].extra_request_body == {"route": "openrouter-fallback"}
    assert client.static_candidates[2].base_url == "https://api.openai.example/v1"
    assert client.static_candidates[2].top_p == 0.8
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
    assert client.model == LINNEX_LLM_FREE_MODEL
    assert client.candidate_resolver is not None
    assert client.static_candidates == ()
    assert client.platform_default_free_pool is True
    assert client.first_token_timeout == 9.0
    assert client.candidate_cooldown_seconds == 4.0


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
            ),
        ),
    )
    try:
        set_settings(settings)
        with production_llm_env():
            client = make_test_llm_client_factory().create(
                provider=LINNEX_LLM_PROVIDER,
                model_name=LINNEX_LLM_FREE_MODEL,
            )
    finally:
        set_settings(original_settings)

    assert isinstance(client, LLMClient)
    assert client.platform_default_free_pool is True
    assert client.candidate_resolver is not None
    assert client.static_candidates == ()


def test_create_transport_llm_client_uses_linnex_default_provider_as_platform_route() -> None:
    original_settings = get_settings()
    settings = BaseSettings(
        testing=False,
        llm=LLMConfig(
            provider=LINNEX_LLM_PROVIDER,
            default_strategy="configured",
            default_model=LINNEX_LLM_FREE_MODEL,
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
    assert client.platform_default_free_pool is True
    assert client.candidate_resolver is not None
    assert client.static_candidates == ()


@pytest.mark.asyncio
async def test_linnex_llm_accepts_concrete_free_pool_model(openai_api: OpenAIEmulator) -> None:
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
            )
    finally:
        set_settings(original_settings)

    assert isinstance(client, LLMClient)
    assert client.llm_provider == "openrouter"
    assert client.model == "qwen/qwen3-coder:free"
    with pytest.raises(ValueError, match="Cannot override a model"):
        _ = await client.chat([text_message("hello")], model="paid", flow_turn=openai_api.turn())
    assert client.platform_default_free_pool is True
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
                        model="groq:llama-3.1-8b-instant",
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
@pytest.mark.parametrize("status", [404, 429])
async def test_stream_falls_back_before_first_chunk_on_http_status(
    openai_api: OpenAIEmulator,
    status: int,
    unique_id: str,
) -> None:
    primary_model = f"primary-fail-{status}-{unique_id}"
    fallback_model = f"fallback-fast-{status}-{unique_id}"
    openai_api.models.update(
        {
            primary_model: lambda: router_refusal(status),
            fallback_model: sse_text("fallback-ok"),
        }
    )
    client = _client_for(
        [
            _candidate(primary_model, base_url=openai_api.base_url),
            _candidate(fallback_model, base_url=openai_api.base_url),
        ],
    )
    message = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
    assert get_message_text(message) == "fallback-ok"
    assert [request.model for request in openai_api.requests] == [
        primary_model,
        fallback_model,
    ]


@pytest.mark.asyncio
async def test_all_free_fail_then_authored_reserve_succeeds(openai_api: OpenAIEmulator, unique_id: str) -> None:
    free_model = f"free-refused-{unique_id}"
    paid_model = f"paid-ok-{unique_id}"
    openai_api.models.update(
        {
            free_model: rate_limited(5),
            paid_model: sse_text("paid-ok"),
        }
    )
    client = LLMClient(
        cooldowns=make_test_cooldowns(),
        model=free_model,
        connection_id=router_connection_id("openai", "test-key"),
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(free_model, base_url=openai_api.base_url, source="platform_free"),
            _candidate(paid_model, base_url=openai_api.base_url, source="fallback"),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        platform_default_free_pool=True,
    )
    message = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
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
            free_model: rate_limited(5),
            paid_model: rate_limited(5),
        }
    )
    client = LLMClient(
        cooldowns=make_test_cooldowns(),
        model=free_model,
        connection_id=router_connection_id("openai", "test-key"),
        base_url=openai_api.base_url,
        llm_provider="openai",
        candidates=[
            _candidate(free_model, base_url=openai_api.base_url, source="platform_free"),
            _candidate(paid_model, base_url=openai_api.base_url, source="fallback"),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        platform_default_free_pool=True,
    )
    with pytest.raises(httpx2.HTTPStatusError):
        _ = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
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
        cooldowns=make_test_cooldowns(),
        model=str(candidate.model),
        connection_id=candidate.connection_id,
        base_url=candidate.base_url,
        llm_provider=candidate.provider,
        candidates=[candidate],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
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
        , flow_turn=openai_api.turn())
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
        cooldowns=make_test_cooldowns(),
        model=str(candidate.model),
        connection_id=candidate.connection_id,
        base_url=candidate.base_url,
        llm_provider=candidate.provider,
        candidates=[candidate],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
    )
    with pytest.raises(RuntimeError, match="compatible with request parameters"):
        async for _event in client.stream(
            [text_message("hello")],
            response_format={"type": "json_object"},
            flow_turn=openai_api.turn(),
        ):
            raise AssertionError("stream must not yield")
    assert openai_api.requests == []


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
        cooldowns=make_test_cooldowns(),
        model="free-no-tools",
        connection_id=router_connection_id("openai", "test-key"),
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
                source="fallback",
            ),
        ],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
    )
    with pytest.raises(RuntimeError, match="compatible with request parameters"):
        _ = await client.chat([text_message("hello")], tools=_tools_payload(), flow_turn=openai_api.turn())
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
        cooldowns=make_test_cooldowns(),
        model="free-no-tools",
        connection_id=router_connection_id("openai", "test-key"),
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
    )
    message = await client.chat([text_message("hello")], tools=_tools_payload(), flow_turn=openai_api.turn())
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
            _ = await client.chat([text_message("hello")], tools=_tools_payload(), flow_turn=openai_api.turn())
        assert not openai_api.requests
        return
    message = await client.chat([text_message("hello")], tools=_tools_payload(), flow_turn=openai_api.turn())
    assert get_message_text(message) == "byok-ok"
    assert [request.model for request in openai_api.requests] == ["byok"]
    assert openai_api.requests[0].body["tools"] == _tools_payload()


@pytest.mark.asyncio
async def test_empty_candidates_platform_pool_without_paid_raises(openai_api: OpenAIEmulator) -> None:
    client = LLMClient(
        cooldowns=make_test_cooldowns(),
        model="unused",
        connection_id=router_connection_id("openai", "test-key"),
        base_url="https://example.invalid/v1",
        llm_provider="openai",
        candidates=[],
        first_token_timeout=0.05,
        candidate_cooldown_seconds=0.0,
        timeout=2.0,
        platform_default_free_pool=True,
    )
    with pytest.raises(RuntimeError, match="no available free models"):
        _ = await client.chat([text_message("hello")], flow_turn=openai_api.turn())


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
        cooldowns=make_test_cooldowns(),
        model="no-tools-0",
        connection_id=router_connection_id("openai", "test-key"),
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
    )
    message = await client.chat([text_message("hello")], tools=_tools_payload(), flow_turn=openai_api.turn())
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
        cooldowns=make_test_cooldowns(),
        model="text-0",
        connection_id=router_connection_id("openai", "test-key"),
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
    , flow_turn=openai_api.turn())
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
        cooldowns=make_test_cooldowns(),
        model="plain-0",
        connection_id=router_connection_id("openai", "test-key"),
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
    )
    message_events: list[object] = []
    async for event in client.stream(
        [text_message("hello")],
        response_format={"type": "json_object"},
        flow_turn=openai_api.turn(),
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
            "tools-0": rate_limited(5),
            "tools-1": rate_limited(5),
            "tools-2": sse_text("should-not-run"),
            "paid": sse_text("paid-ok"),
        }
    )
    client = LLMClient(
        cooldowns=make_test_cooldowns(),
        model="tools-0",
        connection_id=router_connection_id("openai", "test-key"),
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
                source="fallback",
            ),
        ],
        first_token_timeout=0.5,
        candidate_cooldown_seconds=0.0,
        timeout=5.0,
        max_candidates_total=2,
        platform_default_free_pool=True,
    )
    message = await client.chat([text_message("hello")], tools=_tools_payload(), flow_turn=openai_api.turn())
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
            cooldowns=make_test_cooldowns(),
            model=fail_model,
            connection_id=router_connection_id("openai", "test-key"),
            base_url=openai_api.base_url,
            llm_provider="openai",
            candidates=[fail_on_server, ok_on_server],
            first_token_timeout=0.5,
            candidate_cooldown_seconds=5.0,
            timeout=5.0,
        )
        message = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
        assert get_message_text(message) == "ok"
        ttl = await redis.ttl(cooldown_redis_key(fail_on_server))
        assert 20 <= ttl <= 30
        raw_cooldown = await redis.get(cooldown_redis_key(fail_on_server))
        assert raw_cooldown is not None
        record = parse_candidate_cooldown_payload(raw_cooldown)
        assert record.error_class == AIProviderErrorClass.RATE_LIMITED
        assert record.http_status == 429
        with pytest.raises(RuntimeError, match="no eligible model"):
            _ = await _client_for([fail_on_server]).chat([text_message("hello")], flow_turn=openai_api.turn())
        second = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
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
            cooldowns=make_test_cooldowns(),
            model=fail_model,
            connection_id=router_connection_id("openai", "test-key"),
            base_url=openai_api.base_url,
            llm_provider="openai",
            candidates=[fail_on_server, ok_on_server],
            first_token_timeout=0.5,
            candidate_cooldown_seconds=5.0,
            timeout=5.0,
        )
        message = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
        assert get_message_text(message) == "ok"
        ttl = await redis.ttl(cooldown_redis_key(fail_on_server))
        assert 20 <= ttl <= 30
        second = await client.chat([text_message("hello")], flow_turn=openai_api.turn())
        assert get_message_text(second) == "ok"
        assert [request.model for request in openai_api.requests] == [
            fail_model,
            ok_model,
            ok_model,
        ]
    finally:
        _ = await redis.delete(cooldown_redis_key(fail_on_server))


@pytest.mark.asyncio
async def test_context_skip_before_transport_and_independent_packet_route(openai_api: OpenAIEmulator) -> None:
    primary = _candidate("short", base_url=openai_api.base_url, context_length=32)
    secondary = _candidate("wide", base_url=openai_api.base_url, context_length=4096)
    client = _client_for([primary, secondary])
    bound = await client.text_route(secondary)
    assert bound.context_length == 4096 and bound.model == "wide"
    alternate = secondary.with_connection(router_connection_id("openai", "another-profile"), base_url=openai_api.base_url)
    assert (await client.text_route(alternate)).connection_id == alternate.connection_id != client.connection_id
    assert client.model == "short" and client.static_candidates == (primary, secondary)
    assert (await client.text_route()).context_length == 32
    openai_api.models.update({"wide": sse_text("fits")})
    prompt = ("обязательный вопрос " * 16).strip()
    _ = await client.chat([text_message(prompt)], llm_context=_context_profile(), flow_turn=openai_api.turn())
    assert [request.model for request in openai_api.requests] == ["wide"]
    assert openai_api.requests[0].body["messages"] == [{"role": "user", "content": prompt}]


@pytest.mark.asyncio
async def test_context_attempt_finishes_before_next_route_starts(openai_api: OpenAIEmulator) -> None:
    client = _client_for([
        _candidate("short", base_url=openai_api.base_url, context_length=256),
        _candidate("wide", base_url=openai_api.base_url, context_length=4096),
    ])
    openai_api.models["wide"] = sse_text("ok")
    policy = _context_profile()
    policy.budget.max_input_tokens = 4096
    policy.budget.active_window_tokens = 3072
    policy.compaction = "force"
    phases: list[str] = []

    def handler(candidate: LLMCallConfig | None):
        assert candidate and candidate.model
        model = candidate.model

        async def reduce_history(request: SummaryRequest) -> DialogueWindow:
            phases.append(model)
            if model == "short":
                return DialogueWindow(incomplete=True, calls=1)
            return DialogueWindow(request.end, "Done", calls=1)

        return reduce_history

    async def finish(usage: LLMContextUsage | None) -> None:
        assert not openai_api.requests
        phases.append("abort" if usage is None else f"saved {usage.summarized_messages}")

    async for _ in client.stream(
        [text_message("past " * 480), text_message("current")], llm_context=policy,
        flow_turn=openai_api.turn(), summary_handler=handler, on_context_ready=finish,
    ):
        assert phases == ["short", "abort", "wide", "saved 1"]
    assert [request.model for request in openai_api.requests] == ["wide"]


@pytest.mark.asyncio
@pytest.mark.parametrize("windows", [(128000, 4096), (4096, 128000)])
async def test_structured_packet_replanned_on_confirmed_refusal(
    openai_api: OpenAIEmulator, unique_id: str, windows: tuple[int, int],
) -> None:
    models = [f"first-{unique_id}", f"second-{unique_id}"]
    candidates = [
        _candidate(name, base_url=openai_api.base_url, context_length=size)
        for name, size in zip(models, windows, strict=True)
    ]
    openai_api.models.update({models[0]: lambda: router_refusal(429), models[1]: sse_text('{"n":1}')})
    client = _client_for(candidates)
    assert (await client.text_route()).context_length == windows[0]
    seen: list[tuple[int, int]] = []
    schema: JsonObject = {"type": "json_object"}
    source = "Счёт 832.  甲\n" * 25

    def prepare(
        candidate: LLMCallConfig | None, policy: LLMContextProfile, limit: int, schema_tokens: int,
    ) -> list[Message]:
        assert candidate and candidate.context_length and schema_tokens > 0
        assert policy.budget.output_reserve_tokens == 512
        seen.append((candidate.context_length, limit))
        return [text_message(f"{limit}\n{source}")]

    events = [event async for event in client.stream(
        [text_message(source)], llm_context={"profile": "standard"}, packet_factory=prepare,
        max_tokens=512, response_format=schema, flow_turn=openai_api.turn(),
    )]
    assert events
    assert seen == [(n, n - 512 - 256) for n in windows]
    assert [r.model for r in openai_api.requests] == models
    for request, (_, limit) in zip(openai_api.requests, seen, strict=True):
        assert request.body["messages"] == [{"role": "user", "content": f"{limit}\n{source}"}]
        assert request.body["response_format"] == schema
        assert request.body["max_tokens"] == 512


@pytest.mark.asyncio
async def test_impossible_document_never_reaches_transport(openai_api: OpenAIEmulator) -> None:
    candidate = _candidate("tiny-doc", base_url=openai_api.base_url, context_length=512)
    client = _client_for([candidate])

    def cannot_prepare(
        _candidate: LLMCallConfig | None, _policy: LLMContextProfile, _limit: int, _schema_tokens: int,
    ) -> list[Message]:
        raise AssertionError("A model with no room for its schema cannot run the document planner")

    with pytest.raises(LLMContextBudgetError) as error:
        _ = [e async for e in client.stream(
            [text_message("body")], max_tokens=500, llm_context={"profile": "compact"},
            response_format={"type": "json_object"}, packet_factory=cannot_prepare, flow_turn=openai_api.turn(),
        )]
    assert error.value.code == "document_catalog"
    assert not openai_api.requests


@pytest.mark.asyncio
async def test_unknown_window_is_skipped_before_dispatch_and_prompt_cap_is_not_double_charged(
    openai_api: OpenAIEmulator, unique_id: str,
) -> None:
    unknown = _candidate(f"unlisted-{unique_id}", base_url=openai_api.base_url, context_length=None)
    unknown.input_token_limit = 3000
    only_unknown = _client_for([unknown])
    only_unknown.require_model_window = True
    with pytest.raises(LLMContextBudgetError, match="window"):
        _ = await only_unknown.text_route()
    with pytest.raises(LLMContextBudgetError, match="window"):
        _ = await only_unknown.chat([text_message("body")], flow_turn=openai_api.turn())
    assert not openai_api.requests
    model = f"limited-{unique_id}"
    bounded = _candidate(model, base_url=openai_api.base_url, context_length=64000)
    bounded.input_token_limit = 1500
    bounded.output_token_limit = 600
    openai_api.models.update({model: sse_text('{"n":1}')})
    client = _client_for([unknown, bounded])
    route = await client.text_route()
    assert route.model == model and route.input_token_limit == 1500
    limits: list[int] = []

    def prepare(
        candidate: LLMCallConfig | None, _policy: LLMContextProfile, limit: int, schema_tokens: int,
    ) -> list[Message]:
        assert candidate and candidate.model == model and schema_tokens > 0
        limits.append(limit)
        return [text_message("body")]

    _ = [e async for e in client.stream(
        [text_message("body")], max_tokens=600, llm_context={"profile": "standard"},
        response_format={"type": "json_object"}, packet_factory=prepare, flow_turn=openai_api.turn(),
    )]
    assert limits == [1500 - 256]
    assert [(r.model, r.body["max_tokens"]) for r in openai_api.requests] == [(model, 600)]
    with pytest.raises(LLMContextBudgetError) as info:
        _ = [e async for e in client.stream(
            [text_message("body")], max_tokens=601, llm_context={"profile": "standard"},
            response_format={"type": "json_object"}, packet_factory=prepare, flow_turn=openai_api.turn(),
        )]
    assert info.value.code == "output_limit"
    assert len(openai_api.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("refusal", [404, 429])
async def test_auto_checks_context_before_binding_one_connection_per_slot(
    openai_api: OpenAIEmulator, unique_id: str, refusal: int,
) -> None:
    def choice(name: str, window: int, slot: int = 0, provider: str = "groq") -> PoolCandidate:
        model = f"{name}-{unique_id}"
        return PoolCandidate(
            provider=provider, model=model, context_length=window, automatic=True, pool_slot=slot,
            supported_parameters=frozenset({"response_format"}),
            record=PlatformFreeModelRecord(provider, model, 1, window, ("response_format",), ("text",), ("text",)),
        ).with_connection(router_connection_id(provider, "test-key"), base_url=openai_api.base_url)

    tiny = choice("tiny", 1024)
    fits = choice("fits", 8192)
    extra = choice("not-authorized-after-post", 16384)
    same = choice("same-account", 4096, 1)
    other = choice("other-account", 4096, 1, "cerebras")
    reserve = other if refusal == 429 else same
    openai_api.models.update({fits.record.id: lambda: router_refusal(refusal), reserve.record.id: sse_text('{"n":1}')})
    client = _client_for([tiny, fits, extra, same, other])
    client.max_candidates_total = 2
    measured: list[int] = []

    def prepare(
        candidate: LLMCallConfig | None, _policy: LLMContextProfile, limit: int, _schema_tokens: int,
    ) -> list[Message]:
        assert candidate and candidate.context_length
        measured.append(candidate.context_length)
        if limit < 2000:
            raise LLMContextBudgetError("Not enough text capacity", code="document_whole")
        return [text_message("body")]

    _ = [e async for e in client.stream(
        [text_message("body")], max_tokens=300, llm_context={"profile": "standard"},
        response_format={"type": "json_object"}, packet_factory=prepare, flow_turn=openai_api.turn(),
    )]
    assert measured == [1024, 8192, 4096]
    assert [(r.model, r.route.attempt) for r in openai_api.requests] == [(fits.record.id, 0), (reserve.record.id, 1)]


@pytest.mark.asyncio
async def test_fixed_summary_uses_catalog_window_and_wire_limit_without_borrowing_it_on_override(
    openai_api: OpenAIEmulator, unique_id: str, free_catalog: FreeCatalog,
) -> None:
    model = f"small-summary-{unique_id}"
    row = AIModelRecord(
        provider="openai", model_id=model, capabilities=(AICapability.LLM_SUMMARIZE,),
        context_length=4096, payload={"top_provider": {"max_completion_tokens": 384}, "max_input_tokens": 3000},
    )
    await free_catalog.put(row)
    client = _client_for([_candidate(model, base_url=openai_api.base_url, context_length=65536)])
    client.require_model_window = True
    client.context_length = 65536
    route = await client.text_route()
    assert (route.context_length, route.input_token_limit, route.max_tokens) == (4096, 3000, 384)
    openai_api.models[model] = sse_text("summary")
    result = await client.chat(
        [text_message("body")], llm_context={"profile": "off", "budget": "max"}, flow_turn=openai_api.turn(),
    )
    assert get_message_text(result) == "summary"
    assert openai_api.requests[0].body["max_tokens"] == 384
    with pytest.raises(LLMContextBudgetError) as error:
        _ = await client.chat([text_message("body")], model=f"missing-{unique_id}", flow_turn=openai_api.turn())
    assert error.value.code == "document_window"
    assert len(openai_api.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("case", "count", "reason"), [
    ("smaller", 2, None),
    ("same", 1, "document_progress"),
    ("veto", 1, "input_limit"),
    ("exhausted", 1, "document_calls"),
    ("twice", 2, "input_limit"),
])
async def test_only_confirmed_context_refusal_can_rebuild_one_strictly_smaller_packet(
    openai_api: OpenAIEmulator, case: str, count: int, reason: str | None,
) -> None:
    model = "sizing"
    client = _client_for([_candidate(name, base_url=openai_api.base_url, context_length=4096) for name in [model, "other"]])
    rejected = router_refusal(400)
    if case == "veto":
        del rejected.headers["x-linnex-model-refused"]
    replies = iter([rejected, router_refusal(422) if case == "twice" else sse_text("ok")()])
    openai_api.models[model] = lambda: next(replies)
    plans: list[tuple[int, int]] = []

    def prepare(
        candidate: LLMCallConfig | None, policy: LLMContextProfile, limit: int, schema_tokens: int,
    ) -> list[Message]:
        assert candidate and candidate.model == model and schema_tokens
        plans.append((limit, policy.document_call_limit))
        return [text_message(" test" * (800 if len(plans) == 1 or case == "same" else 360))]

    async def run() -> None:
        _ = [e async for e in client.stream(
            [text_message(" test" * 800)], llm_context={"document_max_calls": 1 if case == "exhausted" else 5},
            max_tokens=300, response_format={"type": "json_object"}, packet_factory=prepare, flow_turn=openai_api.turn(),
        )]

    if reason:
        with pytest.raises(LLMContextBudgetError) as error:
            await run()
        assert error.value.code == reason
    else:
        await run()
    assert [(r.model, r.route.attempt) for r in openai_api.requests] == [(model, n) for n in range(count)]
    if count == 2:
        assert plans[1][0] < plans[0][0] and plans[1][1] == plans[0][1] - 1
        assert openai_api.requests[1].body["messages"] == [{"role": "user", "content": " test" * 360}]


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["length", "content_filter", None])
async def test_terminal_classification_does_not_depend_on_provider_or_json_validity(
    openai_api: OpenAIEmulator, reason: str | None,
) -> None:
    model = "bounded-external"
    openai_api.models[model] = sse_text('{"complete":true}', finish_reason=reason)
    openai_api.models["unexpected"] = sse_text("do not replay")
    client = _client_for([
        _candidate(model, base_url=openai_api.base_url, context_length=12288),
        _candidate("unexpected", base_url=openai_api.base_url, context_length=12288),
    ])
    with pytest.raises(LLMStreamIncompleteError) as error:
        _ = [e async for e in client.stream(
            [text_message("read")], flow_turn=openai_api.turn(), response_format={"type": "json_object"},
        )]
    assert isinstance(error.value, LLMOutputLimitError) is (reason == "length")
    assert [request.model for request in openai_api.requests] == [model]
    assert "complete" not in str(error.value).replace("incomplete", "")


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["length", None])
async def test_text_summary_only_increases_verified_automatic_output_on_confirmed_stop(
    openai_api: OpenAIEmulator, reason: str | None,
) -> None:
    model = "text-private"
    candidate = _candidate(model, base_url=openai_api.base_url, context_length=4096).model_copy(
        update={"output_token_limit": 1500},
    )
    route = await _client_for([candidate]).text_route()
    replies = iter([sse_text("do not accept", finish_reason=reason), sse_text("accepted")])
    openai_api.models[model] = lambda: next(replies)()
    profile = LLMContextProfile.for_text_packet(2000)
    budget = profile.budget.document_attempt(window=route.context_length, input_cap=None, output_cap=route.max_tokens)
    assert (budget.output_reserve_tokens, budget.output_ceiling) == (1024, 1500)
    session = TextSummarySession(
        route, profile.model_copy(update={"budget": budget}), TiktokenTokenCounter(),
        budget.input_limit(route.context_length, None), True, 2,
    )
    source = "Read this full document"
    plan = session.plan(source, "Summarize")
    if reason is None:
        with pytest.raises(LLMStreamIncompleteError) as error:
            _ = await session.summarize(source, plan, turn=openai_api.turn())
        assert not isinstance(error.value, LLMOutputLimitError)
    else:
        assert await session.summarize(source, plan, turn=openai_api.turn()) == "accepted"
    assert [r.body["max_tokens"] for r in openai_api.requests] == ([1024] if reason is None else [1024, 1500])
    assert session.remaining == 2 - len(openai_api.requests)
