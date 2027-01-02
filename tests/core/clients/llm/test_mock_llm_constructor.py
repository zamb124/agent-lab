"""MockLLM получает Redis в конструкторе. Сеттера клиента нет."""

from __future__ import annotations

import pytest
from a2a.helpers.proto_helpers import get_message_text
from pydantic import BaseModel, Field

from core.clients.llm.mock import (
    MockLLM,
    clear_mock_responses_redis,
    encode_mock_queue,
    get_or_create_global_mock_llm,
    mock_llm_capture_key,
    pop_mock_array_response,
    read_mock_llm_capture,
    setup_mock_responses_redis,
    start_mock_llm_capture,
    stop_mock_llm_capture,
)
from core.clients.llm.mock_control import build_node_mock_llm
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.logging.attributes import LOG_TEST_SCOPE
from core.logging.bind import bind_test_scope
from core.logging.context import unbind_log_context
from core.test_scope import resolve_test_scope
from tests.fixtures.messages import text_message


def _redis() -> RedisClient:
    return RedisClient(get_settings().database.redis_url)


def test_mock_llm_constructor_rejects_incomplete_redis_binding() -> None:
    with pytest.raises(ValueError, match="model is required"):
        _ = MockLLM(model_name="   ")
    with pytest.raises(ValueError, match="redis_key must not be empty"):
        _ = MockLLM(redis_key="   ")
    with pytest.raises(ValueError, match="redis_key requires redis_client"):
        _ = MockLLM(redis_key="queue")
    with pytest.raises(ValueError, match="strict_redis_queue requires redis_key"):
        _ = MockLLM(strict_redis_queue=True)


@pytest.mark.asyncio
async def test_mock_llm_without_redis_uses_local_queue() -> None:
    mock = MockLLM(model_name="mock-local")
    _ = mock.configure(response_queue=[{"type": "text", "content": "from-memory"}])
    text = get_message_text(await mock.chat([text_message("ping")]))
    assert text == "from-memory"
    again = get_message_text(await mock.chat([text_message("ping")]))
    assert again == "Mock LLM ответ"


@pytest.mark.asyncio
async def test_mock_llm_local_queue_wins_over_redis(unique_id: str) -> None:
    redis = _redis()
    scope = f"local_wins_{unique_id}"
    bind_test_scope(scope)
    try:
        await setup_mock_responses_redis(
            redis,
            [{"type": "text", "content": "from-redis"}],
            test_scope=scope,
        )
        mock = MockLLM(redis_client=redis)
        _ = mock.configure(response_queue=[{"type": "text", "content": "from-memory"}])
        text = get_message_text(await mock.chat([text_message("ping")]))
        assert text == "from-memory"
        stored = await redis.get(f"mock_llm:responses:{scope}")
        assert stored is not None
        assert "from-redis" in stored
    finally:
        await clear_mock_responses_redis(redis, test_scope=scope)
        unbind_log_context(LOG_TEST_SCOPE)
        await redis.close()


@pytest.mark.asyncio
async def test_mock_queue_preserves_nested_arrays_and_objects(unique_id: str) -> None:
    redis = _redis()
    key = f"mock_control:{unique_id}:tool:documents_patch_access"
    try:
        _ = await redis.set(key, encode_mock_queue([
            "ответ", {"arguments": {"members": [], "options": {}, "rows": [[], {}]}},
        ]), ttl=60)
        assert await pop_mock_array_response(redis, key) == "ответ"
        assert await pop_mock_array_response(redis, key) == {
            "arguments": {"members": [], "options": {}, "rows": [[], {}]},
        }
        assert await pop_mock_array_response(redis, key) is None
    finally:
        _ = await redis.delete(key)
        await redis.close()


async def test_mock_llm_pops_scope_queue_then_fails_closed(unique_id: str) -> None:
    redis = _redis()
    scope = f"pop_{unique_id}"
    bind_test_scope(scope)
    try:
        await setup_mock_responses_redis(
            redis,
            [{"type": "text", "content": "only-once"}],
            test_scope=scope,
        )
        mock = MockLLM(redis_client=redis)
        text = get_message_text(await mock.chat([text_message("ping")]))
        assert text == "only-once"
        with pytest.raises(
            ValueError, match=f"MockLLM queue exhausted: mock_llm:responses:{scope}"
        ):
            _ = await mock.chat([text_message("ping")])
    finally:
        await clear_mock_responses_redis(redis, test_scope=scope)
        unbind_log_context(LOG_TEST_SCOPE)
        await redis.close()


@pytest.mark.asyncio
async def test_mock_llm_without_scope_does_not_read_redis(unique_id: str) -> None:
    settings = get_settings()
    previous_default = settings.test_scope_default
    settings.test_scope_default = ""
    redis = _redis()
    scope = f"unused_{unique_id}"
    unbind_log_context(LOG_TEST_SCOPE)
    try:
        assert resolve_test_scope() is None
        await setup_mock_responses_redis(
            redis,
            [{"type": "text", "content": "should-stay"}],
            test_scope=scope,
        )
        mock = MockLLM(redis_client=redis)
        text = get_message_text(await mock.chat([text_message("ping")]))
        assert text == "Mock LLM ответ"
        stored = await redis.get(f"mock_llm:responses:{scope}")
        assert stored is not None
        assert "should-stay" in stored
    finally:
        settings.test_scope_default = previous_default
        await clear_mock_responses_redis(redis, test_scope=scope)
        await redis.close()


@pytest.mark.asyncio
async def test_strict_queue_missing_key_and_empty_array(unique_id: str) -> None:
    redis = _redis()
    missing_key = f"mock_control:{unique_id}:missing"
    empty_key = f"mock_control:{unique_id}:empty"
    try:
        missing = MockLLM(
            redis_client=redis,
            redis_key=missing_key,
            strict_redis_queue=True,
        )
        with pytest.raises(ValueError, match=f"MockLLM strict queue exhausted: {missing_key}"):
            _ = await missing.chat([text_message("ping")])

        _ = await redis.set(empty_key, "[]", ttl=60)
        empty = MockLLM(
            redis_client=redis,
            redis_key=empty_key,
            strict_redis_queue=True,
        )
        with pytest.raises(ValueError, match=f"MockLLM queue exhausted: {empty_key}"):
            _ = await empty.chat([text_message("ping")])
    finally:
        _ = await redis.delete(empty_key)
        await redis.close()


@pytest.mark.asyncio
async def test_mock_llm_capture_requires_redis_and_scope(unique_id: str) -> None:
    redis = _redis()
    scope = f"capture_{unique_id}"
    bind_test_scope(scope)
    try:
        _ = await start_mock_llm_capture(redis, scope)
        memory = MockLLM(model_name=f"mock-capture-memory-{unique_id}")
        _ = await memory.chat([text_message("memory")])
        assert await read_mock_llm_capture(redis, scope) == []

        traced = MockLLM(model_name=f"mock-capture-{unique_id}", redis_client=redis)
        _ = await traced.chat([text_message("traced")])
        captured = await read_mock_llm_capture(redis, scope)
        assert len(captured) == 1
        assert captured[0]["model"] == traced.model
        messages = captured[0]["messages"]
        assert isinstance(messages, list)
        first = messages[0]
        assert isinstance(first, dict)
        assert first["text"] == "traced"
    finally:
        await stop_mock_llm_capture(redis, scope)
        unbind_log_context(LOG_TEST_SCOPE)
        await redis.close()


def test_get_or_create_rejects_blank_model() -> None:
    with pytest.raises(ValueError, match="model is required"):
        _ = get_or_create_global_mock_llm("  ")


@pytest.mark.asyncio
async def test_get_or_create_refuses_late_redis_bind(unique_id: str) -> None:
    model = f"mock-late-{unique_id}"
    created = get_or_create_global_mock_llm(model)
    assert get_or_create_global_mock_llm(model) is created
    redis = _redis()
    try:
        with pytest.raises(RuntimeError, match="created without Redis"):
            _ = get_or_create_global_mock_llm(model, redis_client=redis)
    finally:
        await redis.close()


@pytest.mark.asyncio
async def test_get_or_create_keeps_the_first_redis_client(unique_id: str) -> None:
    model = f"mock-bound-{unique_id}"
    first = _redis()
    second = _redis()
    try:
        created = get_or_create_global_mock_llm(model, redis_client=first)
        assert get_or_create_global_mock_llm(model, redis_client=first) is created
        assert get_or_create_global_mock_llm(model) is created
        with pytest.raises(RuntimeError, match="another Redis client"):
            _ = get_or_create_global_mock_llm(model, redis_client=second)
    finally:
        await first.close()
        await second.close()


@pytest.mark.asyncio
async def test_build_node_mock_llm_reads_only_its_queue(unique_id: str) -> None:
    redis = _redis()
    session_id = f"sess_{unique_id}"
    key = f"mock_control:{session_id}:node:llm_1"
    try:
        _ = await redis.set(
            key,
            encode_mock_queue([{"type": "text", "content": "node-answer"}]),
            ttl=60,
        )
        other = build_node_mock_llm(redis, session_id, "tool", "llm_1")
        with pytest.raises(
            ValueError,
            match=f"MockLLM strict queue exhausted: mock_control:{session_id}:tool:llm_1",
        ):
            _ = await other.chat([text_message("ping")])
        stored = await redis.get(key)
        assert stored is not None
        assert "node-answer" in stored

        mock = build_node_mock_llm(redis, session_id, "node", "llm_1")
        assert mock.redis_client is redis
        text = get_message_text(await mock.chat([text_message("ping")]))
        assert text == "node-answer"
        with pytest.raises(ValueError, match=f"MockLLM queue exhausted: {key}"):
            _ = await mock.chat([text_message("ping")])
    finally:
        _ = await redis.delete(key)
        await redis.close()


def test_capture_key_rejects_blank_scope() -> None:
    with pytest.raises(ValueError, match="test_scope must not be empty"):
        _ = mock_llm_capture_key("   ")

@pytest.mark.asyncio
async def test_structured_fallback_respects_string_bounds() -> None:
    class Output(BaseModel):
        answer: str = Field(min_length=3)
        summary: str = Field(max_length=4)

    mock = MockLLM(model_name="bounded")
    result = await mock.chat([text_message("ping")], response_model=Output)
    assert len(result.answer) >= 3
    assert result.summary == "Mock"
