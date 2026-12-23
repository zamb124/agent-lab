"""Формирование ответов платформенных текстовых операций."""

from __future__ import annotations

from core.ai.router_flow import ProxyTurn
from core.text_transforms import TextTransformService
from core.types import JsonObject


async def invoke_text_summarize(
    service: TextTransformService,
    *,
    turn: ProxyTurn,
    text: str,
    instruction: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    max_output_tokens: int | None = None,
) -> JsonObject:
    summary = await service.summarize(
        text, turn=turn,
        instruction=instruction,
        provider=provider,
        model=model,
        max_output_tokens=max_output_tokens,
    )
    return {"summary": summary}


async def invoke_llm_complete(
    service: TextTransformService,
    *,
    turn: ProxyTurn,
    prompt: str,
    system: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    max_output_tokens: int | None = None,
) -> JsonObject:
    text = await service.complete(
        prompt, turn=turn,
        system=system,
        provider=provider,
        model=model,
        max_output_tokens=max_output_tokens,
    )
    return {"text": text}


async def invoke_text_format_markdown(
    service: TextTransformService,
    *,
    turn: ProxyTurn,
    text: str,
) -> JsonObject:
    markdown = await service.format_markdown(text, turn=turn)
    return {"markdown": markdown}
