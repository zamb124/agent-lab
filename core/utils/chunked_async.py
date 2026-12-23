"""
Нарезка последовательностей на чанки и асинхронный map / map-reduce без зависимости от apps/.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import TypeVar

from core.utils.background import run_with_log_context

T = TypeVar("T")
R = TypeVar("R")


def chunk_sequence(items: Sequence[T], chunk_size: int) -> list[list[T]]:
    if chunk_size < 1:
        raise ValueError("chunk_size must be >= 1")
    if not items:
        return []
    return [list(items[i : i + chunk_size]) for i in range(0, len(items), chunk_size)]


async def run_bounded_map(
    items: Sequence[T],
    process: Callable[[T], Awaitable[R]],
    *,
    max_concurrent: int,
) -> list[R]:
    """Каждый свободный воркер сразу забирает следующий элемент. Порядок результата сохраняется."""
    if max_concurrent < 1:
        raise ValueError("max_concurrent must be >= 1")
    if not items:
        return []

    pending = enumerate(items)
    results: dict[int, R] = {}

    async def worker() -> None:
        for index, item in pending:
            results[index] = await process(item)

    workers = [
        run_with_log_context(worker(), name="bounded_map.worker", background_kind="bounded_map")
        for _ in range(min(max_concurrent, len(items)))
    ]
    try:
        _ = await asyncio.gather(*workers)
    except BaseException:
        for task in workers:
            _ = task.cancel()
        _ = await asyncio.gather(*workers, return_exceptions=True)
        raise
    return [results[index] for index in range(len(items))]


async def run_chunked_map(
    items: Sequence[T],
    chunk_size: int,
    process_chunk: Callable[[list[T]], Awaitable[R]],
    *,
    max_concurrent: int,
) -> list[R]:
    return await run_bounded_map(chunk_sequence(items, chunk_size), process_chunk, max_concurrent=max_concurrent)


async def map_reduce_tree(
    leaves: list[T],
    *,
    chunk_size: int,
    map_batch: Callable[[list[T]], Awaitable[R]],
    merge_batch: Callable[[list[R]], Awaitable[R]],
    max_concurrent: int,
) -> R:
    """
    Дерево map-reduce: листья режутся на чанки не больше chunk_size, map_batch на каждый чанк;
    промежуточные уровни — merge_batch по чанкам, пока не останется один результат или финальный merge.

    Если len(leaves) <= chunk_size — один вызов map_batch(leaves).
    """
    if chunk_size < 1:
        raise ValueError("chunk_size must be >= 1")
    if max_concurrent < 1:
        raise ValueError("max_concurrent must be >= 1")
    if not leaves:
        raise ValueError("leaves must be non-empty")

    if chunk_size == 1 and len(leaves) > 1:
        raise ValueError("chunk_size must be >= 2 to reduce multiple leaves")
    if len(leaves) <= chunk_size:
        return await map_batch(leaves)

    current: list[R] = await run_chunked_map(
        leaves,
        chunk_size,
        map_batch,
        max_concurrent=max_concurrent,
    )

    while len(current) > chunk_size:
        current = await run_chunked_map(
            current,
            chunk_size,
            merge_batch,
            max_concurrent=max_concurrent,
        )

    if len(current) == 1:
        return current[0]
    return await merge_batch(current)
