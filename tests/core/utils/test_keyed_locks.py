"""Одна очередь на ключ и event loop, без удержания неактивных ключей."""

import asyncio
import weakref

import pytest

from core.utils.keyed_locks import KeyedLocks


async def test_busy_key_does_not_block_other_keys_or_stall_after_cancellation() -> None:
    locks = KeyedLocks[str]()
    entered = asyncio.Event()

    async def waiter() -> None:
        entered.set()
        async with locks["busy"]:
            pytest.fail("waiter entered while the owner held the key")

    async with locks["busy"]:
        task = asyncio.create_task(waiter())
        await entered.wait()
        async with locks["other"]:
            assert locks["busy"].locked()
            _ = task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    async with locks["busy"]:
        assert locks["busy"].locked()


async def test_idle_keys_are_released() -> None:
    locks = KeyedLocks[str]()
    async with locks["temporary"]:
        owner = weakref.ref(locks["temporary"])
    assert owner() is None


async def test_same_key_is_independent_in_another_event_loop() -> None:
    locks = KeyedLocks[bytes]()

    async def elsewhere() -> bool:
        return locks[b"program"].locked()

    async with locks[b"program"]:
        assert not await asyncio.to_thread(asyncio.run, elsewhere())
