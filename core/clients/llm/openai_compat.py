"""OpenAI-compatible request helpers shared by LLM clients."""

from __future__ import annotations

from math import isfinite

from core.a2a.usage_tokens import coerce_usage_token_count
from core.types import JsonObject, require_json_object


def chat_token_counts(usage: JsonObject) -> tuple[int, int, bool]:
    """Check both OpenAI and internal A2A counters without turning missing evidence into a free call."""
    confirmed = usage.get("usage_unconfirmed", False) is False

    def counter(field: str, alias: str | None = None) -> int:
        nonlocal confirmed
        try:
            value = coerce_usage_token_count(usage.get(field, usage.get(alias) if alias else None), field)
            if alias and alias in usage and field in usage and coerce_usage_token_count(usage[alias], alias) != value:
                confirmed = False
        except ValueError:
            confirmed = False
            return 0
        if value < 0:
            confirmed = False
            return 0
        return value

    prompt = counter("prompt_tokens", "input_tokens")
    completion = counter("completion_tokens", "output_tokens")
    if usage.get("total_tokens") is not None and counter("total_tokens") != prompt + completion:
        confirmed = False
    return prompt, completion, confirmed


def merge_openai_compatible_usage_into_usage_data(
    usage: JsonObject, usage_data: JsonObject
) -> None:
    """
    Заполняет usage_data из объекта usage финального чанка/ответа chat completions.

    Токены — стандартные поля OpenAI. Поля cost / cost_details — расширения
    (OpenRouter и др. совместимые шлюзы); пишем только если ключ есть и значение число.
    """
    for key in ("usage_unconfirmed", "provider_reported_cost", "provider_upstream_inference_cost"):
        _ = usage_data.pop(key, None)

    input_tokens, output_tokens, confirmed = chat_token_counts(usage)
    if not confirmed:
        usage_data["usage_unconfirmed"] = True
    usage_data["input_tokens"] = input_tokens
    usage_data["output_tokens"] = output_tokens
    # These are subsets of prompt_tokens. Keep explicit zero distinct from unknown.
    _ = usage_data.pop("prompt_tokens_details", None)
    prompt_details = usage.get("prompt_tokens_details", usage.get("input_tokens_details"))
    if isinstance(prompt_details, dict):
        counters: JsonObject = {
            key: prompt_details[key]
            for key in (
                "cached_tokens", "cache_write_tokens", "cache_write_5m_tokens", "cache_write_1h_tokens",
                "cache_write_tokens_details",
            )
            if key in prompt_details
        }
        if counters:
            usage_data["prompt_tokens_details"] = counters
    elif prompt_details is not None:
        usage_data["usage_unconfirmed"] = True
    usage_data["total_tokens"] = input_tokens + output_tokens

    cost = usage.get("cost")
    if cost is not None:
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and isfinite(cost) and cost >= 0:
            usage_data["provider_reported_cost"] = float(cost)
        else:
            usage_data["usage_unconfirmed"] = True

    details = usage.get("cost_details")
    if isinstance(details, dict):
        cost_details = require_json_object(details, "llm.usage.cost_details")
        upstream = cost_details.get("upstream_inference_cost")
        if isinstance(upstream, (int, float)) and not isinstance(upstream, bool):
            usage_data["provider_upstream_inference_cost"] = float(upstream)


__all__ = [
    "chat_token_counts",
    "merge_openai_compatible_usage_into_usage_data",
]
