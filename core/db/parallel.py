"""One connection budget for independent operations on service databases."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable


async def across_databases[K, V](
    databases: Iterable[K], run: Callable[[K], Awaitable[V]]
) -> dict[K, V]:
    """Bound pressure on the shared cluster and join all children before returning."""
    slots = asyncio.Semaphore(4)

    async def execute(database: K) -> V:
        async with slots:
            return await run(database)

    async with asyncio.TaskGroup() as tasks:
        pending = {db: tasks.create_task(execute(db)) for db in dict.fromkeys(databases)}
    return {db: task.result() for db, task in pending.items()}
