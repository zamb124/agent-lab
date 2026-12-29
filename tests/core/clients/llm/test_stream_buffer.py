"""Lossless LLM delivery under backpressure, protocol boundaries and cancellation."""

import asyncio
from collections.abc import AsyncGenerator

import pytest
from a2a.types import (
    Artifact,
    Part,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)

from core.clients.llm.messages import StreamEvent
from core.clients.llm.stream_buffer import buffered_stream

pytestmark = pytest.mark.asyncio


def delta(text: str, name: str = "response") -> TaskArtifactUpdateEvent:
    return TaskArtifactUpdateEvent(
        task_id="t", context_id="c", append=True,
        artifact=Artifact(artifact_id=name, name=name, parts=[Part(text=text)]),
    )


async def test_order_and_metadata_survive_a_slow_sink() -> None:
    first = delta("С")
    first.artifact.metadata.update({"model": "actual"})
    status = TaskStatusUpdateEvent(task_id="t", context_id="c", status=TaskStatus(state=TaskState.TASK_STATE_WORKING))
    last = delta("!")
    last.last_chunk = True
    events = [first, *map(delta, "лово"), delta("1", "reasoning"), delta("2", "reasoning"), status, delta("🙂"), last]
    original = [e.SerializeToString() for e in events]
    drained = asyncio.Event()

    async def source() -> AsyncGenerator[StreamEvent]:
        for item in events:
            yield item
        drained.set()

    async with buffered_stream(source()) as stream:
        assert await anext(stream) == first
        await asyncio.wait_for(drained.wait(), 1)
        rest = [item async for item in stream]
    assert rest == [delta("л"), delta("ово"), *events[5:]]
    assert original == [e.SerializeToString() for e in events]


async def test_deadline_flushes_without_next_token_and_first_token_does_not_wait() -> None:
    resume = asyncio.Event()

    async def source() -> AsyncGenerator[StreamEvent]:
        yield delta("a")
        await resume.wait()
        yield delta("b")
        yield delta("c")
        await asyncio.Event().wait()

    async with buffered_stream(source()) as stream:
        assert await asyncio.wait_for(anext(stream), 1) == delta("a")
        resume.set()
        assert await asyncio.wait_for(anext(stream), 1) == delta("bc")


@pytest.mark.parametrize(("size", "max_read"), [(1, 66), (270000, 3)])
async def test_saturated_queue_stops_reader_and_closes_it_on_abort(size: int, max_read: int) -> None:
    count = 0
    closed = asyncio.Event()
    busy = asyncio.Event()

    async def source() -> AsyncGenerator[StreamEvent]:
        nonlocal count
        try:
            for _ in range(1000):
                count += 1
                if count == max_read:
                    busy.set()
                yield delta("z" * size)
        finally:
            closed.set()

    async with buffered_stream(source()) as stream:
        assert await anext(stream) == delta("z" * size)
        await asyncio.wait_for(busy.wait(), 1)
        assert count == max_read
    assert closed.is_set()


async def test_failure_after_output_never_swallows_pending_data() -> None:
    async def source() -> AsyncGenerator[StreamEvent]:
        for char in "abcdef":
            yield delta(char)
        raise ConnectionError("broken")

    async with buffered_stream(source()) as stream:
        assert await anext(stream) == delta("a")
        assert await anext(stream) == delta("bcdef")
        with pytest.raises(ConnectionError, match="broken"):
            await anext(stream)


async def test_only_plain_adjacent_appends_are_mergeable() -> None:
    events = [delta(str(i)) for i in range(12)]
    events[2].metadata.update({"platformEventId": "id"})
    events[3].artifact.parts[0].metadata.update({"kind": "citation"})
    events[4].artifact.parts.append(Part(text="second"))
    events[5].artifact.parts[0].media_type = "text/plain"
    events[6].artifact.extensions.append("ext")
    events[7].append = False
    events[8].context_id = "other"
    events[9].task_id = "other"
    events[10].artifact.artifact_id = "other"
    events[11].last_chunk = True

    async def source() -> AsyncGenerator[StreamEvent]:
        for item in events:
            yield item

    async with buffered_stream(source()) as stream:
        assert [event async for event in stream] == events


async def test_exit_before_first_read_does_not_start_provider() -> None:
    started = False

    async def source() -> AsyncGenerator[StreamEvent]:
        nonlocal started
        started = True
        yield delta("late")

    async with buffered_stream(source()):
        pass
    await asyncio.sleep(0)
    assert not started


async def test_long_multilingual_stream_preserves_every_boundary_under_backpressure() -> None:
    blocks = [("раз🙂", "response"), ("二", "reasoning"), ("e\u0301", "response")]
    events: list[StreamEvent] = []
    for i, (word, name) in enumerate(blocks):
        events.extend(delta(word * 53, name) for _ in range(257))
        events.append(TaskStatusUpdateEvent(task_id="t", context_id="c", metadata={"index": i}))
    original = [event.SerializeToString() for event in events]

    async def source() -> AsyncGenerator[StreamEvent]:
        for event in events:
            yield event

    async with buffered_stream(source()) as stream:
        index = 0
        received: list[str] = []
        async for item in stream:
            word, name = blocks[index]
            if isinstance(item, TaskArtifactUpdateEvent):
                assert item.artifact.name == name and item.ByteSize() <= 8192
                received.append(item.artifact.parts[0].text)
            else:
                assert item == events[(index + 1) * 258 - 1]
                assert "".join(received) == word * (53 * 257)
                assert 1 < len(received) < 257
                received.clear()
                index += 1
            await asyncio.sleep(0)
    assert index == len(blocks) and not received
    assert original == [event.SerializeToString() for event in events]
