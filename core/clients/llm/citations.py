"""Подстановка адресов только из выбранных компилятором источников."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator

from a2a.types import TaskArtifactUpdateEvent, TaskStatusUpdateEvent

from core.a2a.codec import part_has_text
from core.clients.llm.messages import StreamEvent

_LINK = re.compile(
    r"\]\((?P<target>[^)\s]*)\)|(?P<bare>source:[\w-]+|https?://[^\s<>\])]+|www\.[^\s<>\])]+)",
    re.IGNORECASE,
)
_BOUNDARY = re.compile(r"\s+")


def resolve_source_links(text: str, sources: dict[str, str]) -> str:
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
    events: AsyncIterator[StreamEvent], sources: dict[str, str],
) -> AsyncIterator[StreamEvent]:
    """Удерживаем последнее слово, чтобы адрес не просочился по частям в SSE."""
    pending = ""
    last: TaskArtifactUpdateEvent | None = None
    async for event in events:
        if isinstance(event, TaskArtifactUpdateEvent) and event.artifact.name == "response":
            text = pending + "".join(p.text for p in event.artifact.parts if part_has_text(p))
            end = 0
            for separator in _BOUNDARY.finditer(text):
                end = separator.end()
            if event.last_chunk:
                end = len(text)
            pending = text[end:]
            last = event
            if end:
                yield _text_chunk(event, resolve_source_links(text[:end], sources))
            continue
        if isinstance(event, TaskStatusUpdateEvent):
            if pending and last is not None:
                yield _text_chunk(last, resolve_source_links(pending, sources))
                pending = ""
            if event.status.HasField("message"):
                for part in event.status.message.parts:
                    if part_has_text(part):
                        part.text = resolve_source_links(part.text, sources)
        yield event
    if pending and last is not None:
        yield _text_chunk(last, resolve_source_links(pending, sources))


def _text_chunk(event: TaskArtifactUpdateEvent, text: str) -> TaskArtifactUpdateEvent:
    chunk = TaskArtifactUpdateEvent()
    chunk.CopyFrom(event)
    chunk.artifact.parts[0].text = text
    del chunk.artifact.parts[1:]
    return chunk
