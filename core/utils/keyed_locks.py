"""Local queues for equal keys. Waiting tasks do not hold database connections."""

import asyncio
import threading
import weakref
from collections.abc import Hashable


class KeyedLocks[K: Hashable]:
    """One lock per event loop and active key. Keys disappear with the last waiter."""

    def __init__(self) -> None:
        self._guard: threading.Lock = threading.Lock()
        self._loops: weakref.WeakKeyDictionary[
            asyncio.AbstractEventLoop, weakref.WeakValueDictionary[K, asyncio.Lock]
        ] = weakref.WeakKeyDictionary()

    def __getitem__(self, key: K) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        with self._guard:
            locks = self._loops.get(loop)
            if locks is None:
                locks = weakref.WeakValueDictionary[K, asyncio.Lock]()
                self._loops[loop] = locks
            lock = locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                locks[key] = lock
            return lock
