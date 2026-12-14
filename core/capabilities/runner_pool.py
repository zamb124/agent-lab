"""Общие ресурсы компиляции SDK в процессе Sandbox."""

import asyncio
from weakref import WeakValueDictionary

from core.config.models import SandboxExecConfig


class BuildPool:
    def __init__(self, config: SandboxExecConfig) -> None:
        self.slots: asyncio.Semaphore = asyncio.Semaphore(config.build_concurrency)
        self.concurrency: int = config.build_concurrency
        self.timeout: float = config.build_timeout_seconds
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def lock(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())
