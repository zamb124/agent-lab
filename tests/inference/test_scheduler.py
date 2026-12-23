import asyncio
import threading

import pytest
from fastapi import Response

from apps.inference.scheduler import (
    ExecutionStopped,
    Overloaded,
    Scheduler,
    TextBatch,
    check_cancelled,
)


async def test_cancellation_keeps_active_slot_until_actual_completion() -> None:
    scheduler = Scheduler(1, 5)
    worker = asyncio.create_task(scheduler.serve())
    started = threading.Event()
    release = threading.Event()
    completed: list[str] = []

    def first() -> Response:
        started.set()
        assert release.wait(5)
        completed.append("first")
        return Response()

    def second() -> Response:
        completed.append("second")
        return Response()

    try:
        task = asyncio.create_task(scheduler.submit("company", 1, first))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        queued = asyncio.create_task(scheduler.submit("other", 0, second))
        await asyncio.sleep(0)
        with pytest.raises(Overloaded):
            await scheduler.submit("third", 0, second)
        assert not completed
        release.set()
        await queued
        assert completed == ["first", "second"]
    finally:
        release.set()
        scheduler.close()
        await worker


@pytest.mark.parametrize("cancel_all", [False, True])
async def test_batch_cancellation_requires_every_caller(cancel_all: bool) -> None:
    scheduler = Scheduler(2, 5)
    started, release, stopped = threading.Event(), threading.Event(), threading.Event()

    def combine(items: list[TextBatch]) -> list[Response]:
        assert len(items) == 2
        started.set()
        assert release.wait(5)
        try:
            check_cancelled()
        except ExecutionStopped:
            stopped.set()
            raise
        return [Response(item.texts[0]) for item in items]

    tasks = [
        asyncio.create_task(scheduler.submit(
            "tenant", 1, Response, batch=TextBatch(("m", "g", "r"), [value], 2, 10, combine, tokens=1),
        ))
        for value in ("first", "second")
    ]
    worker = asyncio.create_task(scheduler.serve())
    try:
        assert await asyncio.to_thread(started.wait, 2)
        for task in tasks if cancel_all else tasks[:1]:
            assert task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert scheduler.busy == {"cpu"}
        release.set()
        if not cancel_all:
            assert (await tasks[1]).body == b"second"
        await scheduler.drain(Response)
        assert stopped.is_set() == cancel_all
        assert not scheduler.busy and not scheduler.pending
    finally:
        release.set()
        scheduler.close()
        await worker


async def test_timeout_stops_compute_before_next_step_and_releases_device() -> None:
    scheduler = Scheduler(2, 0.5)
    started, release, stopped = threading.Event(), threading.Event(), threading.Event()

    def compute() -> Response:
        started.set()
        assert release.wait(5)
        try:
            check_cancelled()
        except ExecutionStopped:
            stopped.set()
            raise
        pytest.fail("Computation continued after timeout")

    worker = asyncio.create_task(scheduler.serve())
    try:
        with pytest.raises(TimeoutError):
            await scheduler.submit("tenant", 0, compute)
        assert started.is_set() and scheduler.busy == {"cpu"}
        release.set()
        await scheduler.drain(Response)
        assert stopped.is_set() and not scheduler.busy

        def next_request() -> Response:
            check_cancelled()
            return Response()

        assert (await scheduler.submit("tenant", 0, next_request)).status_code == 200
    finally:
        release.set()
        scheduler.close()
        await worker


async def test_drain_has_reserved_capacity_and_cannot_overtake_admitted_work() -> None:
    scheduler = Scheduler(1, 5)
    events: list[str] = []

    def record(label: str) -> Response:
        events.append(label)
        return Response()

    first = asyncio.create_task(scheduler.submit("user", 1, lambda: record("old")))
    await asyncio.sleep(0)
    drain = asyncio.create_task(scheduler.drain(lambda: record("drop")))
    await asyncio.sleep(0)
    worker = asyncio.create_task(scheduler.serve())
    try:
        await asyncio.gather(first, drain)
        assert events == ["old", "drop"]
    finally:
        scheduler.close()
        await worker


async def test_expired_member_cannot_join_live_batch() -> None:
    scheduler = Scheduler(2, 5)
    batch = TextBatch(("m", "g", "r"), ["input"], 8, 256, lambda _: pytest.fail("Expired batch member"), tokens=1)
    valid = asyncio.create_task(scheduler.submit("tenant", 1, Response, batch=batch))
    stale = asyncio.create_task(scheduler.submit("tenant", 1, Response, batch=batch, start_within=0.001))
    await asyncio.sleep(0.02)
    assert stale.done() and len(scheduler.pending) == 1
    worker = asyncio.create_task(scheduler.serve())
    try:
        assert (await valid).status_code == 200
        with pytest.raises(Overloaded):
            await stale
    finally:
        scheduler.close()
        await worker


async def test_distinct_devices_overlap_but_release_waits_for_both() -> None:
    scheduler = Scheduler(4, 10)
    started = {device: threading.Event() for device in ("cpu", "cuda:0")}
    release = {device: threading.Event() for device in started}
    events: list[str] = []

    def block(device: str) -> Response:
        started[device].set()
        assert release[device].wait(5)
        events.append(device)
        return Response()

    def record(label: str) -> Response:
        events.append(label)
        return Response()

    worker = asyncio.create_task(scheduler.serve())
    cpu = asyncio.create_task(scheduler.submit("same", 1, lambda: block("cpu"), device="cpu"))
    gpu = asyncio.create_task(scheduler.submit("same", 1, lambda: block("cuda:0"), device="cuda:0"))
    try:
        assert all(await asyncio.gather(*(asyncio.to_thread(event.wait, 2) for event in started.values())))
        gpu.cancel()
        with pytest.raises(asyncio.CancelledError):
            await gpu
        queued_gpu = asyncio.create_task(scheduler.submit("other", 1, lambda: record("queued"), device="cuda:0"))
        barrier = asyncio.create_task(scheduler.drain(lambda: record("drop")))
        late = asyncio.create_task(scheduler.submit("late", 0, lambda: record("late"), device="cpu"))
        await asyncio.sleep(0)
        release["cpu"].set()
        await cpu
        assert events == ["cpu"] and not late.done() and not barrier.done()
        release["cuda:0"].set()
        await asyncio.gather(queued_gpu, barrier, late)
        assert events == ["cpu", "cuda:0", "queued", "drop", "late"]
    finally:
        for event in release.values():
            event.set()
        scheduler.close()
        await worker


async def test_three_tenants_rotate_and_preserve_fifo() -> None:
    scheduler = Scheduler(9, 5)
    events: list[str] = []

    def record(label: str) -> Response:
        events.append(label)
        return Response()

    jobs = [
        asyncio.create_task(scheduler.submit(name[0], 1, lambda key=name: record(key)))
        for name in ("a1", "a2", "a3", "b1", "b2", "b3", "c1", "c2", "c3")
    ]
    await asyncio.sleep(0)
    worker = asyncio.create_task(scheduler.serve())
    try:
        await asyncio.gather(*jobs)
        assert events == ["a1", "b1", "c1", "a2", "b2", "c2", "a3", "b3", "c3"]
    finally:
        scheduler.close()
        await worker


async def test_close_waits_for_active_device_and_rejects_waiting_jobs() -> None:
    scheduler = Scheduler(2, 5)
    started = threading.Event()
    release = threading.Event()

    def block() -> Response:
        started.set()
        assert release.wait(5)
        return Response()

    worker = asyncio.create_task(scheduler.serve())
    active = asyncio.create_task(scheduler.submit("a", 1, block))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        queued = asyncio.create_task(scheduler.submit("b", 0, Response))
        await asyncio.sleep(0)
        scheduler.close()
        with pytest.raises(Overloaded):
            await queued
        assert not worker.done()
        release.set()
        assert (await active).status_code == 200
    finally:
        release.set()
        scheduler.close()
        await worker


def test_padded_batches_bound_memory_and_retain_original_indices() -> None:
    from apps.inference.shared import InputTooLong, padded_batches

    lengths = [1, 8, 4, 1, 4, 2]
    batches = padded_batches(lengths, 3, 8)
    assert batches == [[1], [2, 4], [5, 0, 3]]
    assert sorted(i for batch in batches for i in batch) == list(range(len(lengths)))
    assert all(len(batch) * max(lengths[i] for i in batch) <= 8 for batch in batches)
    with pytest.raises(InputTooLong) as invalid:
        padded_batches([9, 8, 4, 20], 3, 8)
    assert invalid.value.indices == {0, 3}
