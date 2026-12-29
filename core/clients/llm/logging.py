"""
Доменные шаблоны structured-логов для LLM-клиентов.

Хранятся вне core.logging, потому что доменные данные принадлежат слою
LLM-клиентов. core.logging остаётся универсальным транспортом.
"""

from __future__ import annotations

from core.logging import get_logger
from core.logging.attributes import (
    EVENT_LLM_STREAM_RESPONSE,
    LOG_LLM_DECODE_MS,
    LOG_LLM_DECODE_TPS,
    LOG_LLM_DURATION_MS,
    LOG_LLM_HAS_TOOL_CALLS,
    LOG_LLM_INPUT_TOKENS,
    LOG_LLM_MODEL,
    LOG_LLM_OUTPUT_TOKENS,
    LOG_LLM_OUTPUT_TPS,
    LOG_LLM_PREFILL_MS,
    LOG_LLM_PROVIDER,
    LOG_LLM_SOURCE,
    LOG_LLM_STREAM,
    LOG_LLM_TOTAL_TOKENS,
    LOG_LLM_TTFT_MS,
)
from core.types import JsonObject

_logger = get_logger(__name__)


def compute_llm_output_tokens_per_second(
    *,
    output_tokens: int,
    duration_ms: float,
    ttft_ms: float | None,
) -> float:
    """Скорость получения выходных токенов транспортом после первого токена."""
    if output_tokens <= 0:
        return 0.0
    generation_ms = duration_ms - (ttft_ms if ttft_ms is not None else 0.0)
    generation_seconds = max(generation_ms / 1000.0, 0.001)
    return round(output_tokens / generation_seconds, 2)


def decode_metrics(timings: JsonObject) -> JsonObject:
    """Only explicit engine timings qualify. Never infer GPU speed from SSE arrival times."""
    count = timings.get("predicted_n")
    duration = timings.get("predicted_ms")
    prefill = timings.get("prompt_ms")
    if type(count) is not int or not 0 < count <= 2**31:
        return {}
    if not isinstance(duration, (float, int)) or isinstance(duration, bool) or not 0.001 <= duration <= 86_400_000:
        return {}
    fields: JsonObject = {
        LOG_LLM_DECODE_TPS: round(1000 * count / duration, 2),
        LOG_LLM_DECODE_MS: round(duration, 2),
    }
    if isinstance(prefill, (float, int)) and not isinstance(prefill, bool) and 0 <= prefill <= 86_400_000:
        fields[LOG_LLM_PREFILL_MS] = round(prefill, 2)
    return fields


def log_llm_stream_response(
    *,
    has_tool_calls: bool,
    usage: JsonObject,
    provider: str | None = None,
    model: str | None = None,
    source: str | None = None,
    duration_ms: float | None = None,
    ttft_ms: float | None = None,
    output_tokens_per_second: float | None = None,
    timings: JsonObject | None = None,
) -> None:
    """
    Структурированный лог об агрегированном ответе LLM-стрима.

    Поля выровнены с core.logging.attributes (LOG_LLM_*) и core.tracing.attributes
    (ATTR_LLM_*) для единой схемы между логами и спанами.
    """
    fields: JsonObject = {
        LOG_LLM_STREAM: True,
        LOG_LLM_HAS_TOOL_CALLS: has_tool_calls,
    }
    if provider is not None:
        fields[LOG_LLM_PROVIDER] = provider
    if model is not None:
        fields[LOG_LLM_MODEL] = model
    if source is not None:
        fields[LOG_LLM_SOURCE] = source
    if duration_ms is not None:
        fields[LOG_LLM_DURATION_MS] = round(duration_ms, 2)
    if ttft_ms is not None:
        fields[LOG_LLM_TTFT_MS] = round(ttft_ms, 2)
    if output_tokens_per_second is not None:
        fields[LOG_LLM_OUTPUT_TPS] = round(output_tokens_per_second, 2)

    raw_input_tokens = usage.get("input_tokens") or usage.get("prompt_tokens") or 0
    raw_output_tokens = usage.get("output_tokens") or usage.get("completion_tokens") or 0
    input_tokens = (
        int(raw_input_tokens)
        if isinstance(raw_input_tokens, (int, float)) and not isinstance(raw_input_tokens, bool)
        else 0
    )
    output_tokens = (
        int(raw_output_tokens)
        if isinstance(raw_output_tokens, (int, float)) and not isinstance(raw_output_tokens, bool)
        else 0
    )
    raw_total_tokens = usage.get("total_tokens")
    total_tokens = (
        int(raw_total_tokens)
        if isinstance(raw_total_tokens, (int, float)) and not isinstance(raw_total_tokens, bool)
        else input_tokens + output_tokens
    )
    fields[LOG_LLM_INPUT_TOKENS] = input_tokens
    fields[LOG_LLM_OUTPUT_TOKENS] = output_tokens
    fields[LOG_LLM_TOTAL_TOKENS] = total_tokens
    if output_tokens_per_second is None and duration_ms is not None:
        fields[LOG_LLM_OUTPUT_TPS] = compute_llm_output_tokens_per_second(
            output_tokens=output_tokens,
            duration_ms=duration_ms,
            ttft_ms=ttft_ms,
        )

    if timings is not None:
        fields.update(decode_metrics(timings))
    _logger.info(EVENT_LLM_STREAM_RESPONSE, **fields)
