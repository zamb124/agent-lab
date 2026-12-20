"""Формирование ответов платформенных текстовых операций."""

from __future__ import annotations

from core.text_transforms import TextTransformService
from core.types import JsonObject


async def invoke_text_summarize(
    service: TextTransformService,
    *,
    text: str,
    instruction: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    max_output_tokens: int | None = None,
) -> JsonObject:
    summary = await service.summarize(
        text,
        instruction=instruction,
        provider=provider,
        model=model,
        max_output_tokens=max_output_tokens,
    )
    return {"summary": summary}


async def invoke_llm_complete(
    service: TextTransformService,
    *,
    prompt: str,
    system: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    max_output_tokens: int | None = None,
) -> JsonObject:
    text = await service.complete(
        prompt,
        system=system,
        provider=provider,
        model=model,
        max_output_tokens=max_output_tokens,
    )
    return {"text": text}


async def invoke_text_format_markdown(
    service: TextTransformService,
    *,
    text: str,
) -> JsonObject:
    markdown = await service.format_markdown(text)
    return {"markdown": markdown}
