"""Подстановка адресов только из выбранных компилятором источников."""

from __future__ import annotations

import re
from collections.abc import AsyncGenerator
from contextlib import aclosing

from a2a.types import TaskArtifactUpdateEvent, TaskStatusUpdateEvent

from core.a2a.codec import part_has_text
from core.clients.llm.messages import StreamEvent

_LINK = re.compile(
    r"\]\((?P<target>[^)\s]*)\)|(?P<bare>source:[\w-]+|https?://[^\s<>\])]+|www\.[^\s<>\])]+)",
    re.IGNORECASE,
)
_BOUNDARY = re.compile(r"\s+")


def _single_source(sources: dict[str, str]) -> str:
    if len(sources) != 1:
        return ""
    url = next(iter(sources.values()))
    return url if url.startswith(("https://", "http://")) else ""


def _source_note(url: str) -> str:
    # Ссылка обозначает найденный материал, а не подтверждение всего ответа.
    return f"\n\n[Материал из памяти]({url})"


def resolve_source_links(text: str, sources: dict[str, str]) -> str:
    result = _resolve_fragment(text, sources)
    url = _single_source(sources)
    if url and result.strip() and url not in result and not _LINK.search(text):
        return result + _source_note(url)
    return result


def _resolve_fragment(text: str, sources: dict[str, str]) -> str:
    """Модель указывает ключ. Незнакомый адрес не превращается в ссылку."""
    def replace(match: re.Match[str]) -> str:
        key = match.group("target") or match.group("bare") or ""
        # В истории собеседника уже подставлены адреса прошлых ответов.
        # Разрешаем их только при точном совпадении с текущей выдачей.
        if key in sources.values() and key.startswith(("https://", "http://")):
            return match.group()
        url = sources.get(key)
        if not url or not url.startswith(("https://", "http://")):
            return "]" if match.group("target") is not None else "(ссылка не подтверждена)"
        if match.group("target") is not None:
            return f"]({url})"
        return f"[Источник]({url})"

    return _LINK.sub(replace, text)


async def stream_source_links(
    events: AsyncGenerator[StreamEvent, None], sources: dict[str, str],
) -> AsyncGenerator[StreamEvent, None]:
    """Удерживаем последнее слово, чтобы адрес не просочился по частям в SSE."""
    pending = ""
    last: TaskArtifactUpdateEvent | None = None
    single = _single_source(sources)
    has_text = False

    def render(fragment: str, *, final: bool) -> str:
        nonlocal single, has_text
        result = _resolve_fragment(fragment, sources)
        has_text = has_text or bool(result.strip())
        if single and _LINK.search(fragment):
            single = ""
        if final and single and has_text:
            result += _source_note(single)
            single = ""
        return result

    async with aclosing(events):
        async for event in events:
            if isinstance(event, TaskArtifactUpdateEvent) and event.artifact.name == "response":
                text = pending + "".join(p.text for p in event.artifact.parts if part_has_text(p))
                end = 0
                for separator in _BOUNDARY.finditer(text):
                    end = separator.end()
                if event.last_chunk:
                    end = len(text)
                pending = text[end:]
                last = None if event.last_chunk else event
                if end:
                    yield _text_chunk(event, render(text[:end], final=event.last_chunk))
                continue
            if isinstance(event, TaskStatusUpdateEvent):
                if last is not None:
                    tail = render(pending, final=True)
                    if tail:
                        yield _text_chunk(last, tail)
                    pending, last = "", None
                if event.status.HasField("message"):
                    for part in event.status.message.parts:
                        if part_has_text(part):
                            part.text = resolve_source_links(part.text, sources)
            yield event
    if last is not None:
        tail = render(pending, final=True)
        if tail:
            yield _text_chunk(last, tail)


def _text_chunk(event: TaskArtifactUpdateEvent, text: str) -> TaskArtifactUpdateEvent:
    chunk = TaskArtifactUpdateEvent()
    chunk.CopyFrom(event)
    chunk.artifact.parts[0].text = text
    del chunk.artifact.parts[1:]
    return chunk
