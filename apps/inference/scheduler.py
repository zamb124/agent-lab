"""One execution owner per device, with a single admission budget. A disconnected requester cannot release a running GPU slot."""

import asyncio
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Event
from time import monotonic
from typing import override

from fastapi import Response
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

# asyncio.to_thread copies the context. Only Events cross the thread boundary.
_cancellations: ContextVar[tuple[Event, ...]] = ContextVar("inference_cancellations", default=())


class ExecutionStopped(Exception):
    """No caller still needs this computation."""


def check_cancelled() -> None:
    signals = _cancellations.get()
    if signals and all(signal.is_set() for signal in signals):
        raise ExecutionStopped


class Overloaded(Exception):
    pass


@dataclass(frozen=True, slots=True)
class TextBatch:
    key: tuple[str, str, str]
    texts: list[str]
    max_inputs: int
    max_tokens: int
    execute: Callable[[list["TextBatch"]], list[Response]]
    tokens: int | None = None


@dataclass(slots=True)
class Work:
    tenant: str
    priority: int
    queued: float
    deadline: float
    run: Callable[[], Response]
    result: asyncio.Future[Response]
    batch: TextBatch | None
    device: str | None
    cancelled: Event = field(default_factory=Event)


class DeviceStream(StreamingResponse):
    """The device lease follows the ASGI body, including cancellation during send."""

    def __init__(self, chunks: Iterator[bytes], close: Callable[[], None]) -> None:
        super().__init__(chunks, media_type="text/event-stream")
        self._close: Callable[[], None] = close
        self.finished: asyncio.Event = asyncio.Event()

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.finished.set()

    async def release(self, timeout: float) -> None:
        try:
            if timeout > 0:
                _ = await asyncio.wait_for(self.finished.wait(), timeout)
        except TimeoutError:
            # The consumer stalled. Release the device even without a final ASGI send.
            return
        finally:
            await asyncio.to_thread(self._close)


class Scheduler:
    def __init__(self, capacity: int, timeout: float) -> None:
        self.capacity: int = capacity
        self.timeout: float = timeout
        self.pending: list[Work] = []
        self.wake: asyncio.Event = asyncio.Event()
        self.closed: bool = False
        self.busy: set[str] = set()
        self.last_turn: dict[tuple[str, str], float] = {}

    async def drain(self, run: Callable[[], Response]) -> None:
        """One reserved slot for the placement writer. No later job can overtake it."""
        if self.closed or any(work.device is None for work in self.pending):
            raise Overloaded
        work = Work("", 0, monotonic(), float("inf"), run, asyncio.get_running_loop().create_future(), None, None)
        self.pending.append(work)
        self.wake.set()
        _ = await work.result

    async def submit(
        self, tenant: str, priority: int, run: Callable[[], Response], *,
        device: str = "cpu", batch: TextBatch | None = None, start_within: float | None = None,
    ) -> Response:
        if self.closed or len(self.pending) >= self.capacity:
            raise Overloaded
        now = monotonic()
        wait = self.timeout if start_within is None else min(self.timeout, start_within)
        if wait <= 0:
            raise Overloaded
        work = Work(tenant, priority, now, now + wait, run, asyncio.get_running_loop().create_future(), batch, device)
        self.pending.append(work)
        self.wake.set()

        def expire() -> None:
            if work in self.pending and not work.result.done():
                self.pending.remove(work)
                work.result.set_exception(Overloaded())

        timer = asyncio.get_running_loop().call_later(wait, expire)
        try:
            async with asyncio.timeout(self.timeout):
                return await work.result
        finally:
            timer.cancel()
            if work.result.cancelled():
                work.cancelled.set()
            if work in self.pending:
                self.pending.remove(work)

    def _group(self, first: Work, now: float) -> list[Work]:
        group = [first]
        batch = first.batch
        if batch is None:
            return group
        if batch.tokens is None:
            return group
        count, tokens = len(batch.texts), batch.tokens
        for work in tuple(self.pending):
            if work.device is None:
                break
            other = work.batch
            if (other is None or work.device != first.device or work.tenant != first.tenant or other.key != batch.key
                    or work.result.done() or now >= work.deadline):
                continue
            if other.tokens is None or count + len(other.texts) > batch.max_inputs or tokens + other.tokens > batch.max_tokens:
                break
            group.append(work)
            self.pending.remove(work)
            count += len(other.texts)
            tokens += other.tokens
        return group

    def _next(self, now: float) -> Work | None:
        # A placement barrier is exclusive, including while other devices finish.
        if self.pending and self.pending[0].device is None:
            return None if self.busy else self.pending[0]
        eligible: list[Work] = []
        for item in self.pending:
            if item.device is None:
                break
            if item.device not in self.busy:
                eligible.append(item)
        if not eligible:
            return None
        return min(eligible, key=lambda w: (
            w.priority - int(now - w.queued),
            self.last_turn.get((w.device or "", w.tenant), 0.0),
            w.queued,
        ))

    async def _run(self, group: list[Work], started: float) -> None:
        first = group[0]
        try:
            with _cancellations.set(tuple(work.cancelled for work in group)):
                if len(group) > 1 and first.batch:
                    responses = await asyncio.to_thread(first.batch.execute, [w.batch for w in group if w.batch])
                else:
                    responses = [await asyncio.to_thread(first.run)]
            if len(responses) != len(group):
                raise ValueError("Invalid response count")
        except Exception as exc:
            for work in group:
                if not work.result.done():
                    work.result.set_exception(exc)
        else:
            elapsed = (monotonic() - started) * 1000
            for work, response in zip(group, responses, strict=True):
                if work.result.done():
                    if isinstance(response, DeviceStream):
                        await response.release(0)
                    continue
                if work.device is not None:
                    delay = (started - work.queued) * 1000
                    response.headers["server-timing"] = f"queue;dur={delay:.3f}, compute;dur={elapsed:.3f}"
                work.result.set_result(response)
                if isinstance(response, DeviceStream):
                    await response.release(self.timeout - (monotonic() - started))
        finally:
            if first.device is not None:
                self.busy.remove(first.device)
                self.wake.set()

    async def serve(self) -> None:
        async with asyncio.TaskGroup() as workers:
            while not self.closed:
                _ = await self.wake.wait()
                now = monotonic()
                item = self._next(now)
                if item is None:
                    self.wake.clear()
                    continue
                self.pending.remove(item)
                if item.result.done():
                    continue
                if now >= item.deadline:
                    item.result.set_exception(Overloaded())
                    continue
                if item.device is None:
                    await self._run([item], now)
                    continue
                group = self._group(item, now)
                # Keep scheduling history only for tenants with queued or active work.
                waiting = {(w.device, w.tenant) for w in self.pending}
                self.last_turn = {k: t for k, t in self.last_turn.items() if k in waiting or k[0] in self.busy}
                self.last_turn[item.device, item.tenant] = now
                self.busy.add(item.device)
                _ = workers.create_task(self._run(group, now))

    def close(self) -> None:
        self.closed = True
        for work in self.pending:
            if not work.result.done():
                work.result.set_exception(Overloaded())
        self.pending.clear()
        self.wake.set()
