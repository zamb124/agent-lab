"""Реальные блокировки узла между процессами, очередь и отмена."""

import asyncio
import sys
from pathlib import Path

import pytest

from apps.sandbox.worker import NodeCapacity


@pytest.mark.parametrize(("slots", "queue"), [(0, 1), (257, 1), (1, -1), (1, 1025)])
def test_invalid_capacity_rejected(tmp_path: Path, slots: int, queue: int) -> None:
    with pytest.raises(ValueError):
        _ = NodeCapacity(tmp_path, slots, queue)


@pytest.mark.asyncio
async def test_independent_process_obeys_node_limit(tmp_path: Path) -> None:
    capacity = NodeCapacity(tmp_path, slots=1, queue=0)
    source = """
import asyncio
import sys
from pathlib import Path

from apps.sandbox.worker import NodeCapacity

async def reserve():
    async with NodeCapacity(Path(sys.argv[1]), slots=1, queue=0).admit():
        print("assigned")

asyncio.run(reserve())
"""
    async with capacity.admit():
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-c", source, str(tmp_path),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, err = await process.communicate()
        assert process.returncode != 0
        assert b"node queue full" in err
        assert not out
    async with capacity.admit():
        assert (tmp_path / "vm-0").exists()


@pytest.mark.asyncio
async def test_cancelled_waiter_and_expired_deadline_release_queue(tmp_path: Path) -> None:
    capacity = NodeCapacity(tmp_path, slots=1, queue=1)
    entered = asyncio.Event()

    async def wait_for_slot() -> None:
        entered.set()
        async with capacity.admit():
            pytest.fail("occupied VM slot was assigned")

    async with capacity.admit():
        task = asyncio.create_task(wait_for_slot())
        _ = await entered.wait()
        with pytest.raises(RuntimeError, match="node queue full"):
            async with capacity.admit():
                pytest.fail("queue limit ignored")
        _ = task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.01):
                await wait_for_slot()
    async with capacity.admit():
        assert (tmp_path / "vm-0").exists()


@pytest.mark.asyncio
async def test_worker_releases_slot_on_failure(tmp_path: Path) -> None:
    capacity = NodeCapacity(tmp_path, slots=2, queue=0)
    async with capacity.admit():
        with pytest.raises(ValueError, match="task failed"):
            async with capacity.admit():
                raise ValueError("task failed")
        async with capacity.admit():
            assert (tmp_path / "vm-1").exists()


@pytest.mark.asyncio
async def test_burst_respects_node_queue_and_recovers(tmp_path: Path) -> None:
    capacity = NodeCapacity(tmp_path, slots=1, queue=16)
    clients = 1024
    waiting = asyncio.Event()
    started = 0
    rejected = 0
    completed = 0
    running = 0

    async def submit() -> None:
        nonlocal started, rejected, completed, running
        started += 1
        if started == clients:
            waiting.set()
        try:
            async with capacity.admit():
                running += 1
                assert running == 1
                await asyncio.sleep(0)
                running -= 1
                completed += 1
        except RuntimeError as exc:
            assert str(exc) == "node queue full"
            rejected += 1

    async with asyncio.TaskGroup() as requests:
        async with capacity.admit():
            for _ in range(clients):
                _ = requests.create_task(submit())
            _ = await waiting.wait()
            assert rejected == clients - capacity.queue
            assert completed == 0
    assert completed == capacity.queue
    assert running == 0
    async with capacity.admit():
        assert len(list(tmp_path.glob("vm-*"))) == 1


@pytest.mark.asyncio
async def test_waiter_precedes_owner_reacquiring_slot(tmp_path: Path) -> None:
    capacity = NodeCapacity(tmp_path, slots=1, queue=2)
    entered = asyncio.Event()
    order: list[int] = []

    async def submit(number: int) -> None:
        entered.set()
        async with capacity.admit():
            order.append(number)

    (tmp_path / "wait-0000").touch()
    async with asyncio.TaskGroup() as group:
        async with capacity.admit():
            _ = group.create_task(submit(1))
            _ = await entered.wait()
        await submit(2)
    assert order == [1, 2]
    assert not list(tmp_path.glob("wait-*"))
