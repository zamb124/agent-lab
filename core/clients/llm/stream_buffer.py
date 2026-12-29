"""One ordered, bounded reader per LLM call. Only plain text deltas may coalesce."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing, asynccontextmanager

from a2a.types import TaskArtifactUpdateEvent

from core.clients.llm.messages import StreamEvent
from core.logging import get_logger
from core.utils.background import run_with_log_context

logger = get_logger(__name__)
_MAX_EVENTS = 64
_MAX_BYTES = 256 * 1024
_BATCH_BYTES = 8192
_BATCH_SECONDS = 0.04


def _text_key(event: StreamEvent) -> tuple[str, str, str, str] | None:
    if not isinstance(event, TaskArtifactUpdateEvent) or not event.append or event.last_chunk:
        return None
    artifact = event.artifact
    if (event.HasField("metadata") or artifact.HasField("metadata") or artifact.description
            or artifact.extensions or not artifact.artifact_id or len(artifact.parts) != 1):
        return None
    part = artifact.parts[0]
    if not part.text or part.filename or part.media_type or part.HasField("metadata"):
        return None
    return event.task_id, event.context_id, artifact.artifact_id, artifact.name


@asynccontextmanager
async def buffered_stream(source: AsyncGenerator[StreamEvent, None]) -> AsyncGenerator[AsyncIterator[StreamEvent]]:
    """Drain accepted events before surfacing a reader failure. Never retry a partial stream."""
    loop = asyncio.get_running_loop()
    started = loop.time()
    ready = asyncio.Condition()
    pending: deque[tuple[StreamEvent, int, float]] = deque()
    queued_bytes = peak_bytes = peak_events = received = emitted = 0
    blocked = 0.0
    finished: float | None = None

    async def read() -> None:
        nonlocal queued_bytes, peak_bytes, peak_events, received, blocked, finished
        try:
            async with aclosing(source):
                async for event in source:
                    size = event.ByteSize()
                    arrived = loop.time()
                    async with ready:
                        # An indivisible oversized tool/status event travels alone.
                        while len(pending) >= _MAX_EVENTS or (pending and queued_bytes + size > _MAX_BYTES):
                            before = loop.time()
                            _ = await ready.wait()
                            blocked += loop.time() - before
                        pending.append((event, size, arrived))
                        received += 1
                        queued_bytes += size
                        peak_bytes = max(peak_bytes, queued_bytes)
                        peak_events = max(peak_events, len(pending))
                        ready.notify_all()
        finally:
            async with ready:
                finished = loop.time()
                ready.notify_all()

    producer = read()
    reader = run_with_log_context(producer, name="llm.stream.reader", background_kind="llm")

    async def consume() -> AsyncGenerator[StreamEvent, None]:
        nonlocal queued_bytes, emitted
        previous = None
        while True:
            async with ready:
                _ = await ready.wait_for(lambda: bool(pending) or finished is not None)
                if not pending:
                    break
                event, size, arrived = pending.popleft()
                queued_bytes -= size
                ready.notify_all()
                key = _text_key(event)
                if isinstance(event, TaskArtifactUpdateEvent) and key is not None and key == previous:
                    deadline = arrived + _BATCH_SECONDS
                    parts = [event.artifact.parts[0].text]
                    while size < _BATCH_BYTES:
                        if not pending:
                            if finished is not None or loop.time() >= deadline:
                                break
                            try:
                                async with asyncio.timeout_at(deadline):
                                    _ = await ready.wait()
                            except TimeoutError:
                                break
                            continue
                        other, length, _ = pending[0]
                        if (size + length > _BATCH_BYTES or not isinstance(other, TaskArtifactUpdateEvent)
                                or _text_key(other) != key):
                            break
                        _ = pending.popleft()
                        queued_bytes -= length
                        size += length
                        parts.append(other.artifact.parts[0].text)
                        ready.notify_all()
                    if len(parts) > 1:
                        combined = TaskArtifactUpdateEvent()
                        combined.CopyFrom(event)
                        combined.artifact.parts[0].text = "".join(parts)
                        event = combined
                previous = key
            emitted += 1
            yield event
        await reader

    try:
        async with aclosing(consume()) as events:
            yield events
    finally:
        _ = reader.cancel()
        _ = await asyncio.gather(reader, return_exceptions=True)
        # The context wrapper may be cancelled before it first awaits read().
        producer.close()
        end = loop.time()
        logger.info(
            "llm.stream.delivery", received=received, emitted=emitted,
            peak_queue_events=peak_events, peak_queue_bytes=peak_bytes,
            backpressure_ms=round(blocked * 1000, 2),
            read_ms=round(((finished or end) - started) * 1000, 2),
            delivery_ms=round((end - started) * 1000, 2),
            cancelled=reader.cancelled(),
        )
