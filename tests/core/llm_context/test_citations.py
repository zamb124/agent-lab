"""Ссылки берутся только из отобранных блоков контекста."""

from collections.abc import AsyncIterator

import pytest
from a2a.types import Artifact, Part, TaskArtifactUpdateEvent, TaskStatusUpdateEvent

from core.clients.llm.citations import resolve_source_links, stream_source_links
from core.clients.llm.messages import StreamEvent

_URL = "https://example.org/document?hash=23456789#p18"


@pytest.mark.asyncio
async def test_citations_across_chunks_and_status() -> None:
    text = "См. [ст. 3](source:abc). [Ложная](https://invalid.test) https://fake.test"
    sources = {"source:abc": _URL}
    expected = f"См. [ст. 3]({_URL}). [Ложная] (ссылка не подтверждена)"

    async def events() -> AsyncIterator[StreamEvent]:
        for char in text:
            yield TaskArtifactUpdateEvent(
                artifact=Artifact(name="response", parts=[Part(text=char)]), append=True,
            )
        status = TaskStatusUpdateEvent()
        status.status.message.parts.append(Part(text=text))
        yield status

    chunks: list[str] = []
    async for event in stream_source_links(events(), sources):
        if isinstance(event, TaskArtifactUpdateEvent):
            chunks.append(event.artifact.parts[0].text)
        else:
            assert event.status.message.parts[0].text == expected
    assert "".join(chunks) == expected


def test_no_source_or_invented_identifier() -> None:
    assert resolve_source_links("[ст. 3](source:123)", {}) == "[ст. 3]"
    assert resolve_source_links("source:123", {"source:123": _URL}) == f"[Источник]({_URL})"


def test_previous_turn_url_requires_current_evidence() -> None:
    text = f"[п. 3]({_URL})"
    assert resolve_source_links(text, {"source:abc": _URL}) == text
    assert resolve_source_links(text, {"source:abc": _URL + "1"}) == "[п. 3]"


@pytest.mark.asyncio
@pytest.mark.parametrize("trailing", ["", " "])
async def test_single_source_omitted_by_model(trailing: str) -> None:
    text = "См. пункт 3." + trailing
    sources = {"source:abc": _URL}
    expected = f"{text}\n\n[Материал из памяти]({_URL})"

    async def events() -> AsyncIterator[StreamEvent]:
        yield TaskArtifactUpdateEvent(
            artifact=Artifact(name="response", parts=[Part(text=text)]), append=True,
        )
        yield TaskStatusUpdateEvent()
        yield TaskStatusUpdateEvent()

    parts = [
        event.artifact.parts[0].text async for event in stream_source_links(events(), sources)
        if isinstance(event, TaskArtifactUpdateEvent)
    ]
    assert "".join(parts) == resolve_source_links(text, sources) == expected
    assert resolve_source_links(text, {}) == text
    assert resolve_source_links(text, {**sources, "source:def": _URL + "1"}) == text
