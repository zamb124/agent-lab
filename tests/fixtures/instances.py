"""Event-loop local service instances. The owning fixture controls their lifetime."""

import asyncio
from collections.abc import Awaitable, Callable, Hashable


class Instances[K, V]:
    """One initialization per key. Only successfully created, stale resources can be replaced."""

    def __init__(
        self,
        start: Callable[[K], Awaitable[V]],
        *,
        identity: Callable[[K], Hashable] | None = None,
        reusable: Callable[[V], bool] | None = None,
    ) -> None:
        self._identity = identity
        self._reusable = reusable
        self._start = start
        self._entries: dict[Hashable, asyncio.Future[V]] = {}

    async def get(self, key: K) -> V:
        identity = self._identity(key) if self._identity else key
        if not isinstance(identity, Hashable):
            raise TypeError("Instances needs a hashable key or an identity function")
        if identity in self._entries:
            # A cancelled request must not cancel another consumer's initialization.
            current = self._entries[identity]
            if not current.done():
                _ = await asyncio.wait((current,))
                return current.result()
            value = current.result()
            if self._reusable is None or self._reusable(value):
                return value

        # Register before yielding. Open the lifespan in the caller's context.
        entry = asyncio.get_running_loop().create_future()
        self._entries[identity] = entry
        try:
            entry.set_result(await self._start(key))
        except asyncio.CancelledError:
            entry.set_exception(RuntimeError(f"Initialization cancelled for {identity}"))
            _ = entry.exception()
            raise
        except Exception as error:
            entry.set_exception(error)
        return entry.result()
