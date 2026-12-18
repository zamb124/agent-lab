"""HTTP transport, совместимый с OpenAI, для LLMClient."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import suppress
from typing import NamedTuple, Protocol

import httpx2
from a2a.helpers.proto_helpers import new_text_message
from a2a.types import (
    Artifact,
    Message,
    Part,
    Role,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)

from core.a2a.codec import struct_from_mapping
from core.ai.models.model_record import AIModelRecord, compatible_reasoning_effort
from core.clients.llm.errors import (
    INTER_CHUNK_WARN_SECONDS as _INTER_CHUNK_WARN_SECONDS,
)
from core.clients.llm.errors import (
    STREAM_IDLE_TIMEOUT_SECONDS,
    LLMStreamIdleTimeoutError,
    LLMStreamUserCancelledError,
)
from core.clients.llm.logging import compute_llm_output_tokens_per_second, log_llm_stream_response
from core.clients.llm.messages import (
    LLMToolCall,
    LLMToolCallFunction,
    StreamEvent,
    build_a2a_message,
)
from core.clients.llm.messages import messages_to_openai as _messages_to_openai
from core.clients.llm.openai_compat import (
    masked_headers as _masked_headers,
)
from core.clients.llm.openai_compat import (
    merge_openai_compatible_usage_into_usage_data as _merge_openai_compatible_usage_into_usage_data,
)
from core.clients.llm.openai_compat import (
    pretty_json as _pretty_json,
)
from core.http.client import ProxyStrategy, get_httpx_client
from core.http.egress_route_preference import (
    egress_prefer_proxy_set,
    normalized_http_origin,
)
from core.logging import get_logger
from core.types import (
    JsonArray,
    JsonObject,
    JsonValue,
    parse_json_object,
    parse_json_value,
    require_json_array,
    require_json_object,
)
from core.utils.background import run_with_log_context

logger = get_logger(__name__)


async def _apply_catalog_reasoning_effort(client: LLMTransportClient, body: JsonObject) -> None:
    effort = body.get("reasoning_effort")
    if not isinstance(effort, str) or effort == "":
        return
    record = await AIModelRecord.by_provider_and_model_id(client.llm_provider, client.model)
    adjusted = compatible_reasoning_effort(record.payload, effort) if record is not None else effort
    if client.llm_provider == "openrouter" and adjusted == "none" and "reasoning" not in body:
        # Отключаем генерацию. Флаг exclude скрыл бы только уже потраченные токены.
        del body["reasoning_effort"]
        body["reasoning"] = {"enabled": False}
        return
    if adjusted == effort:
        return
    logger.info(
        "llm.reasoning_effort_adjusted",
        provider=client.llm_provider,
        model=client.model,
        requested=effort,
        effort=adjusted,
    )
    body["reasoning_effort"] = adjusted


def _stream_tool_index(delta: JsonObject, calls: dict[int, dict[str, str]]) -> int:
    """Indexed streams address fragments by position. Gemini can address calls by ID only."""
    index = delta.get("index")
    call_id = delta.get("id")
    if index is None:
        if not isinstance(call_id, str) or not call_id:
            raise ValueError("LLM tool call requires an index or a non-empty ID")
        for position, call in calls.items():
            if call["id"] == call_id:
                return position
        return max(calls, default=-1) + 1
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError("LLM tool_call.index must be a non-negative integer")
    if index in calls and call_id and calls[index]["id"] and call_id != calls[index]["id"]:
        raise ValueError("Conflicting LLM tool call IDs for one index")
    return index


class LLMInvokeTransportResult(NamedTuple):
    content: str | JsonObject
    usage: JsonObject


class LLMTransportClient(Protocol):
    """Контракт атрибутов, используемый OpenAI-compatible transport."""

    model: str
    api_key: str
    base_url: str
    temperature: float
    max_tokens: int | None
    default_headers: dict[str, str]
    timeout: float
    llm_provider: str
    llm_source: str
    first_token_timeout: float


async def stream_once(
    client: LLMTransportClient,
    messages: list[Message],
    tools: list[JsonObject] | None = None,
    response_format: JsonObject | None = None,
    task_id: str | None = None,
    context_id: str | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    top_k: int | None = None,
    max_tokens: int | None = None,
    frequency_penalty: float | None = None,
    presence_penalty: float | None = None,
    seed: int | None = None,
    reasoning_effort: str | None = None,
    extra_body: JsonObject | None = None,
    extra_headers: dict[str, str] | None = None,
    stream_cancel_poll: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncGenerator[StreamEvent, None]:
    """
    Stream-first метод вызова LLM.

    Принимает A2A Message, возвращает A2A события.

    Аргументы:
        messages: Список сообщений
        tools: Список tools для function calling
        response_format: Формат ответа (json_schema для structured output)
        task_id: ID задачи
        context_id: ID контекста
        temperature: Температура генерации (переопределяет client.temperature)
        top_p: Top-P семплирование (nucleus sampling)
        top_k: Top-K семплирование
        max_tokens: Максимальное количество токенов (переопределяет client.max_tokens)
        frequency_penalty: Штраф за частоту токенов
        presence_penalty: Штраф за присутствие токенов
        seed: Seed для детерминизма
        reasoning_effort: Усилие reasoning (OpenAI-совместимые API)
        extra_body: Доп. поля JSON-тела; мержатся последними (перекрывают остальное)
        extra_headers: Доп. HTTP заголовки; мерж последним (перекрывают Authorization и default_headers)
    """
    task_id = task_id or str(uuid.uuid4())
    context_id = context_id or task_id

    openai_messages = _messages_to_openai(messages)

    headers: dict[str, str] = {
        "Authorization": f"Bearer {client.api_key}",
        "Content-Type": "application/json",
    }
    headers.update(client.default_headers)
    if extra_headers:
        headers.update(extra_headers)

    request_temperature = temperature if temperature is not None else client.temperature
    request_max_tokens = max_tokens if max_tokens is not None else client.max_tokens

    body: JsonObject = {
        "model": client.model,
        "messages": openai_messages,
        "temperature": request_temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
    }

    if request_max_tokens:
        body["max_tokens"] = request_max_tokens

    if top_p is not None:
        body["top_p"] = top_p

    if top_k is not None:
        body["top_k"] = top_k

    if frequency_penalty is not None:
        body["frequency_penalty"] = frequency_penalty

    if presence_penalty is not None:
        body["presence_penalty"] = presence_penalty

    if seed is not None:
        body["seed"] = seed

    if reasoning_effort is not None:
        body["reasoning_effort"] = reasoning_effort

    if tools:
        body["tools"] = tools

    if response_format:
        body["response_format"] = response_format

    if extra_body:
        for key, extra_body_value in extra_body.items():
            body[key] = extra_body_value
    await _apply_catalog_reasoning_effort(client, body)

    logger.debug(
        "llm.request_prepared",
        messages_count=len(openai_messages),
        tools_count=len(tools) if tools else 0,
        has_response_format=bool(response_format),
    )
    logger.info(
        "llm.stream_request",
        llm_request=_pretty_json(
            {
                "url": f"{client.base_url}/chat/completions",
                "headers": _masked_headers(headers),
                "body": body,
            }
        ),
    )

    full_content = ""
    full_reasoning = ""
    content_artifact_id = str(uuid.uuid4())
    reasoning_artifact_id = str(uuid.uuid4())
    tool_calls_buffer: dict[int, dict[str, str]] = {}
    usage_data: JsonObject = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    stream_start_time = time.monotonic()
    ttft_ms: float | None = None

    def _mark_ttft() -> None:
        nonlocal ttft_ms
        if ttft_ms is None:
            ttft_ms = round((time.monotonic() - stream_start_time) * 1000.0, 2)

    async with get_httpx_client(timeout=client.timeout, strategy=ProxyStrategy.SMART) as http_client:
        try:
            async with http_client.stream(
                "POST", f"{client.base_url}/chat/completions", headers=headers, json=body
            ) as http_response:
                if http_response.status_code != 200:
                    _ = await http_response.aread()
                    error_text = http_response.text[:1000]
                    logger.error(
                        "llm.api_error",
                        status_code=http_response.status_code,
                        error_text=error_text,
                        url=f"{client.base_url}/chat/completions",
                        model=client.model,
                        messages_count=len(openai_messages),
                    )
                    # Логируем первые и последние сообщения для отладки
                    if openai_messages:
                        first_content = openai_messages[0].get("content")
                        logger.debug(
                            "llm.api_error.first_message",
                            role=openai_messages[0].get("role"),
                            content_length=len(first_content) if isinstance(first_content, str) else 0,
                        )
                        if len(openai_messages) > 1:
                            last_content = openai_messages[-1].get("content")
                            logger.debug(
                                "llm.api_error.last_message",
                                role=openai_messages[-1].get("role"),
                                content_length=len(last_content) if isinstance(last_content, str) else 0,
                            )
                    _ = http_response.raise_for_status()

                cancelled_evt = asyncio.Event()
                idle_timeout_evt = asyncio.Event()
                # Общая мутабельная переменная: watchdog обновляет/читает last_chunk_time
                last_chunk_time = time.monotonic()
                chunks_received = 0
                idle_watch_task: asyncio.Task[None] | None = None

                async def _watch_idle_and_cancel() -> None:
                    """Watchdog: отмена по poll + idle timeout."""
                    nonlocal last_chunk_time
                    try:
                        while True:
                            await asyncio.sleep(1.0)
                            # 1. Проверяем отмену пользователем
                            if stream_cancel_poll is not None and await stream_cancel_poll():
                                cancelled_evt.set()
                                with suppress(Exception):
                                    await http_response.aclose()
                                return
                            # 2. Проверяем idle timeout
                            idle_seconds = time.monotonic() - last_chunk_time
                            idle_limit = (
                                client.first_token_timeout
                                if chunks_received == 0
                                else STREAM_IDLE_TIMEOUT_SECONDS
                            )
                            if idle_seconds >= idle_limit:
                                logger.error(
                                    "clients.llm.stream.idle.timeout.s",
                                    idle_seconds=idle_seconds,
                                    chunks_received=chunks_received,
                                    model=client.model,
                                )
                                idle_timeout_evt.set()
                                with suppress(Exception):
                                    await http_response.aclose()
                                return
                    except asyncio.CancelledError:
                        raise

                # Watchdog запускается всегда (не только при stream_cancel_poll)
                idle_watch_task = run_with_log_context(
                    _watch_idle_and_cancel(),
                    name=f"llm.stream_idle_watch.{client.model}",
                    background_kind="llm_stream",
                )
                await asyncio.sleep(0)
                try:
                    try:
                        async for line in http_response.aiter_lines():
                            # Обновляем время последнего чанка для watchdog
                            current_time = time.monotonic()
                            inter_chunk_seconds = current_time - last_chunk_time
                            last_chunk_time = current_time
                            chunks_received += 1
                            if inter_chunk_seconds > _INTER_CHUNK_WARN_SECONDS:
                                logger.warning(
                                    "clients.llm.stream.slow.chunk.s",
                                    inter_chunk_seconds=inter_chunk_seconds,
                                    chunks_received=chunks_received,
                                    model=client.model,
                                )
                            if not line.startswith("data:"):
                                continue

                            sse_payload_text = line[5:].removeprefix(" ")
                            if not sse_payload_text:
                                continue
                            if sse_payload_text == "[DONE]":
                                break

                            chunk = parse_json_object(
                                sse_payload_text,
                                "llm.stream.chunk",
                            )
                            error = chunk.get("error")
                            if error is not None:
                                # Providers can reject a tool call after sending HTTP 200.
                                # Do not forward the request or raw model output in the error.
                                code = error.get("code") if isinstance(error, dict) else None
                                if isinstance(code, str) and code.isidentifier() and len(code) <= 64:
                                    raise ValueError(f"llm.stream.provider_error.{code}")
                                raise ValueError("llm.stream.provider_error")

                            # Парсим usage из последнего chunk (stream_options: include_usage)
                            usage = chunk.get("usage")
                            if usage is not None:
                                _merge_openai_compatible_usage_into_usage_data(
                                    require_json_object(usage, "llm.stream.chunk.usage"),
                                    usage_data,
                                )

                            choices = chunk.get("choices")
                            if not isinstance(choices, list) or not choices:
                                continue

                            choice = require_json_object(
                                choices[0],
                                "llm.stream.chunk.choices[0]",
                            )
                            delta_raw = choice.get("delta")
                            delta = (
                                require_json_object(delta_raw, "llm.stream.chunk.choices[0].delta")
                                if delta_raw is not None
                                else {}
                            )

                            # Некоторые шлюзы отдают весь текст только в message.content финального чанка (delta пустой).
                            choice_message_raw = choice.get("message")
                            if isinstance(choice_message_raw, dict):
                                choice_message = require_json_object(
                                    choice_message_raw,
                                    "llm.stream.chunk.choices[0].message",
                                )
                                message_content = choice_message.get("content")
                                if (
                                    isinstance(message_content, str)
                                    and message_content
                                    and not isinstance(delta.get("content"), str)
                                    and not full_content
                                ):
                                    full_content = message_content
                                    _mark_ttft()
                                    yield TaskArtifactUpdateEvent(
                                        context_id=context_id,
                                        task_id=task_id,
                                        artifact=Artifact(
                                            artifact_id=content_artifact_id,
                                            name="response",
                                            parts=[Part(text=message_content)],
                                        ),
                                        append=True,
                                        last_chunk=False,
                                    )

                            # Логируем delta для отладки reasoning (только если есть подозрительные поля)
                            if (
                                delta.get("reasoning")
                                or delta.get("reasoning_content")
                                or delta.get("type") == "reasoning"
                            ):
                                logger.debug("llm.reasoning_delta", delta=delta)

                            content_delta = delta.get("content")
                            if isinstance(content_delta, str) and content_delta:
                                text = content_delta
                                full_content += text
                                _mark_ttft()
                                yield TaskArtifactUpdateEvent(
                                    context_id=context_id,
                                    task_id=task_id,
                                    artifact=Artifact(
                                        artifact_id=content_artifact_id,
                                        name="response",
                                        parts=[Part(text=text)],
                                    ),
                                    append=True,
                                    last_chunk=False,
                                )

                            # Обработка reasoning для моделей o1/o3
                            # Reasoning может приходить в разных форматах:
                            # - delta.reasoning (OpenAI o1/o3)
                            # - delta.reasoning_content (альтернативный формат)
                            # - delta.content с type="reasoning" (некоторые провайдеры)
                            # - choice.delta.reasoning (OpenRouter может использовать другой формат)
                            reasoning_text: str | None = None
                            reasoning = delta.get("reasoning")
                            reasoning_content = delta.get("reasoning_content")
                            if isinstance(reasoning, str) and reasoning:
                                reasoning_text = reasoning
                            elif isinstance(reasoning_content, str) and reasoning_content:
                                reasoning_text = reasoning_content
                            elif delta.get("type") == "reasoning" and isinstance(content_delta, str):
                                reasoning_text = content_delta

                            if reasoning_text:
                                full_reasoning += reasoning_text
                                _mark_ttft()
                                logger.debug(
                                    "llm.reasoning_chunk",
                                    content_length=len(reasoning_text),
                                )
                                yield TaskArtifactUpdateEvent(
                                    context_id=context_id,
                                    task_id=task_id,
                                    artifact=Artifact(
                                        artifact_id=reasoning_artifact_id,
                                        name="reasoning",
                                        parts=[Part(text=reasoning_text)],
                                    ),
                                    append=True,
                                    last_chunk=False,
                                )

                            tool_calls_raw = delta.get("tool_calls")
                            if tool_calls_raw is not None:
                                tool_calls = require_json_array(
                                    tool_calls_raw,
                                    "llm.stream.chunk.choices[0].delta.tool_calls",
                                )
                                for tool_call_value in tool_calls:
                                    tool_call_delta = require_json_object(
                                        tool_call_value,
                                        "llm.stream.chunk.choices[0].delta.tool_calls[]",
                                    )
                                    tool_call_index = _stream_tool_index(
                                        tool_call_delta, tool_calls_buffer
                                    )
                                    if tool_call_index not in tool_calls_buffer:
                                        _mark_ttft()
                                        tool_call_id = tool_call_delta.get("id")
                                        tool_calls_buffer[tool_call_index] = {
                                            "id": tool_call_id if isinstance(tool_call_id, str) else "",
                                            "name": "",
                                            "arguments": "",
                                        }
                                    tool_call_id = tool_call_delta.get("id")
                                    if isinstance(tool_call_id, str) and tool_call_id:
                                        tool_calls_buffer[tool_call_index]["id"] = tool_call_id
                                    function_delta_raw = tool_call_delta.get("function")
                                    if isinstance(function_delta_raw, dict):
                                        function_delta = require_json_object(
                                            function_delta_raw,
                                            "llm.stream.chunk.choices[0].delta.tool_calls[].function",
                                        )
                                        function_name = function_delta.get("name")
                                        if isinstance(function_name, str) and function_name:
                                            tool_calls_buffer[tool_call_index]["name"] = (
                                                function_name
                                            )
                                        function_arguments = function_delta.get("arguments")
                                        if (
                                            isinstance(function_arguments, str)
                                            and function_arguments
                                        ):
                                            tool_calls_buffer[tool_call_index]["arguments"] += (
                                                function_arguments
                                            )
                    except (
                        httpx2.HTTPError,
                        OSError,
                        json.JSONDecodeError,
                        ValueError,
                    ) as exc:
                        if cancelled_evt.is_set():
                            raise LLMStreamUserCancelledError() from exc
                        if idle_timeout_evt.is_set():
                            # Учим SMART что этот origin надо через прокси:
                            # прямое соединение зависает mid-stream.
                            try:
                                origin = normalized_http_origin(
                                    f"{client.base_url}/chat/completions"
                                )
                                await egress_prefer_proxy_set(origin)
                                logger.info(
                                    "llm.stream_origin_marked_proxy_preferred",
                                    origin=origin,
                                    chunks_received=chunks_received,
                                )
                            except Exception as proxy_exc:
                                logger.warning(
                                    "llm.stream_origin_proxy_preference_failed",
                                    error=str(proxy_exc),
                                    error_type=type(proxy_exc).__name__,
                                )
                            raise LLMStreamIdleTimeoutError(
                                idle_seconds=(
                                    client.first_token_timeout
                                    if chunks_received == 0
                                    else STREAM_IDLE_TIMEOUT_SECONDS
                                ),
                                chunks_received=chunks_received,
                            ) from exc
                        raise
                finally:
                    _ = idle_watch_task.cancel()
                    with suppress(asyncio.CancelledError, RuntimeError):
                        await idle_watch_task
        except httpx2.HTTPStatusError as exc:
            logger.error(
                "llm.api_http_error",
                error=str(exc),
                url=f"{client.base_url}/chat/completions",
                model=client.model,
            )
            raise

    if tool_calls_buffer:
        parsed_tool_calls: list[LLMToolCall] = []
        for tool_call_index in sorted(tool_calls_buffer.keys()):
            tool_call_buffer_entry = tool_calls_buffer[tool_call_index]
            if tool_call_buffer_entry["arguments"]:
                try:
                    parsed_arguments: JsonValue = parse_json_value(
                        tool_call_buffer_entry["arguments"],
                        f"llm.tool_calls[{tool_call_index}].arguments",
                    )
                except ValueError as exc:
                    raise ValueError(
                        f"LLM tool call arguments must be valid JSON: {tool_call_buffer_entry['name']}"
                    ) from exc
            else:
                parsed_arguments = {}
            tool_call_arguments = require_json_object(
                parsed_arguments,
                f"llm.tool_calls[{tool_call_index}].arguments",
            )
            parsed_tool_calls.append(
                LLMToolCall(
                    id=tool_call_buffer_entry["id"],
                    type="function",
                    function=LLMToolCallFunction(
                        name=tool_call_buffer_entry["name"],
                        arguments=tool_call_buffer_entry["arguments"],
                    ),
                    name=tool_call_buffer_entry["name"],
                    arguments=tool_call_arguments,
                )
            )

        tool_call_payloads: JsonArray = [
            require_json_object(
                tool_call.model_dump(mode="json", exclude_none=True),
                "llm.tool_calls[]",
            )
            for tool_call in parsed_tool_calls
        ]
        message = build_a2a_message(
            role=Role.ROLE_AGENT,
            parts=[Part(text=full_content)],
            metadata={
                "tool_calls": tool_call_payloads,
                "usage": usage_data,
                "model": client.model,
                "provider": client.llm_provider,
                "source": client.llm_source,
            },
        )
        yield TaskStatusUpdateEvent(
            context_id=context_id,
            task_id=task_id,
            status=TaskStatus(state=TaskState.TASK_STATE_WORKING, message=message),
        )

    stream_duration = time.monotonic() - stream_start_time
    stream_duration_ms = stream_duration * 1000.0
    raw_output_tokens = usage_data.get("output_tokens") or usage_data.get("completion_tokens") or 0
    output_tokens = (
        int(raw_output_tokens)
        if isinstance(raw_output_tokens, (int, float)) and not isinstance(raw_output_tokens, bool)
        else 0
    )
    output_tokens_per_second = compute_llm_output_tokens_per_second(
        output_tokens=output_tokens,
        duration_ms=stream_duration_ms,
        ttft_ms=ttft_ms,
    )

    final_message = (
        new_text_message(full_content, role=Role.ROLE_AGENT) if full_content else None
    )
    if final_message is not None:
        final_message.metadata.CopyFrom(
            struct_from_mapping(
                {
                    "usage": usage_data,
                    "model": client.model,
                    "provider": client.llm_provider,
                    "source": client.llm_source,
                    "ttft_ms": ttft_ms,
                    "output_tokens_per_second": output_tokens_per_second,
                }
            )
        )
    # WORKING: конец одного LLM-вызова внутри A2A-задачи. COMPLETED закрыл бы
    # EventSubscriber / SendMessage до emit_complete flow.
    yield TaskStatusUpdateEvent(
        context_id=context_id,
        task_id=task_id,
        status=TaskStatus(
            state=TaskState.TASK_STATE_WORKING,
            message=final_message,
        ),
    )

    logger.info(
        "llm.stream_complete",
        provider=client.llm_provider,
        model=client.model,
        source=client.llm_source,
        chunks_count=chunks_received,
        content_length=len(full_content),
        reasoning_length=len(full_reasoning),
        tool_calls_count=len(tool_calls_buffer),
        duration_seconds=round(stream_duration, 1),
    )

    log_llm_stream_response(
        url=f"{client.base_url}/chat/completions",
        content=full_content,
        reasoning=full_reasoning if full_reasoning else None,
        tool_calls=[
            {
                "id": entry["id"],
                "name": entry["name"],
                "arguments": entry["arguments"],
            }
            for entry in tool_calls_buffer.values()
        ]
        if tool_calls_buffer
        else None,
        usage=usage_data,
        provider=client.llm_provider,
        model=client.model,
        source=client.llm_source,
        duration_ms=stream_duration_ms,
        ttft_ms=ttft_ms,
        output_tokens_per_second=output_tokens_per_second,
    )


async def invoke_once(
    client: LLMTransportClient,
    messages: list[Message],
    json_output: bool = False,
    max_tokens: int | None = None,
    extra_body: JsonObject | None = None,
    extra_headers: dict[str, str] | None = None,
) -> LLMInvokeTransportResult:
    """
    Non-streaming вызов LLM.

    Удобен для vision/OCR запросов где не нужен streaming.

    Аргументы:
        messages: Список A2A сообщений (может содержать Part(raw=...))
        json_output: Запросить JSON формат ответа
        max_tokens: Максимальное количество токенов
        extra_body: Доп. поля JSON-тела; мержатся последними
        extra_headers: Доп. HTTP заголовки; мерж последним

    Возвращает:
        Строка или dict (при json_output=True)
    """
    openai_messages = _messages_to_openai(messages)

    headers: dict[str, str] = {
        "Authorization": f"Bearer {client.api_key}",
        "Content-Type": "application/json",
    }
    headers.update(client.default_headers)
    if extra_headers:
        headers.update(extra_headers)

    body: JsonObject = {
        "model": client.model,
        "messages": openai_messages,
        "temperature": client.temperature,
        "max_tokens": max_tokens or client.max_tokens or 4096,
    }

    if json_output:
        body["response_format"] = {"type": "json_object"}

    if extra_body:
        for key, extra_body_value in extra_body.items():
            body[key] = extra_body_value
    await _apply_catalog_reasoning_effort(client, body)

    logger.info(
        "llm.invoke_request_prepared",
        model=client.model,
        messages_count=len(openai_messages),
        json_output=json_output,
    )
    logger.info(
        "llm.invoke_request",
        llm_request=_pretty_json(
            {
                "url": f"{client.base_url}/chat/completions",
                "headers": _masked_headers(headers),
                "body": body,
            }
        ),
    )

    async with get_httpx_client(timeout=client.timeout, strategy=ProxyStrategy.SMART) as http_client:
        http_response = await http_client.post(
            f"{client.base_url}/chat/completions",
            headers=headers,
            json=body,
        )

        if http_response.status_code != 200:
            error_text = http_response.text[:1000]
            logger.error(
                "llm.invoke_error",
                status_code=http_response.status_code,
                error_text=error_text,
            )
            _ = http_response.raise_for_status()

        response_payload = parse_json_object(http_response.content, "llm.invoke.response")
        logger.info("llm.invoke_response", llm_response=_pretty_json(response_payload))

    choices = require_json_array(response_payload.get("choices"), "llm.invoke.response.choices")
    if not choices:
        raise ValueError("LLM invoke response must contain at least one choice")
    choice = require_json_object(choices[0], "llm.invoke.response.choices[0]")
    response_message = require_json_object(
        choice.get("message"),
        "llm.invoke.response.choices[0].message",
    )
    content_raw = response_message.get("content")
    content = content_raw if isinstance(content_raw, str) else ""

    logger.info(
        "llm.invoke_complete",
        content_length=len(content) if content else 0,
    )

    usage_raw = response_payload.get("usage")
    usage_data: JsonObject = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    if usage_raw is not None:
        _merge_openai_compatible_usage_into_usage_data(
            require_json_object(usage_raw, "llm.invoke.response.usage"),
            usage_data,
        )

    if json_output and content:
        return LLMInvokeTransportResult(
            content=require_json_object(
                parse_json_value(content, "llm.invoke.response.content"),
                "llm.invoke.response.content",
            ),
            usage=usage_data,
        )

    return LLMInvokeTransportResult(content=content or "", usage=usage_data)


__all__ = ["LLMInvokeTransportResult", "invoke_once", "stream_once"]
