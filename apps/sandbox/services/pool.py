"""Одноразовые VM. Очередь и физический лимит принадлежат узлу Kata."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from contextvars import Context
from weakref import WeakValueDictionary

from core.config.models import SandboxExecConfig
from core.logging import get_logger
from core.sandbox.build import ProgramAttempt, ProgramWorker, deliver_image
from core.sandbox.program import ProgramStore, program_scope
from core.sandbox.registry import SandboxProgram

logger = get_logger(__name__)


class BuildPool:
    def __init__(self, config: SandboxExecConfig) -> None:
        self.slots: asyncio.Semaphore = asyncio.Semaphore(config.build_concurrency)
        self.timeout: int = config.build_timeout_seconds
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def lock(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())


class _Reservation:
    def __init__(self) -> None:
        self.ready: asyncio.Event = asyncio.Event()
        self.release: asyncio.Event = asyncio.Event()
        self.attempt: ProgramAttempt | None = None
        self.error: Exception | None = None
        self.timer: asyncio.TimerHandle | None = None
        self.task: asyncio.Task[None]


class ProgramPool:
    """Один цикл событий на реплику. Изъятие из пула выполняется до первого await."""

    def __init__(self, config: SandboxExecConfig, group: asyncio.TaskGroup) -> None:
        self._group: asyncio.TaskGroup = group
        self._limit: int = config.warm_capacity
        self._ttl: int = config.warm_idle_seconds
        self._idle: dict[str, _Reservation] = {}
        self._recent: dict[str, float] = {}
        self._closing: set[asyncio.Task[None]] = set()
        self._active: int = 0
        self._closed: bool = False

    @classmethod
    @asynccontextmanager
    async def open(cls, config: SandboxExecConfig) -> AsyncGenerator[ProgramPool]:
        async with asyncio.TaskGroup() as group:
            pool = cls(config, group)
            try:
                yield pool
            finally:
                pool._closed = True
                await pool.drain()

    async def wait_ready(self, program_id: str) -> None:
        slot = self._idle[program_id]
        _ = await slot.ready.wait()
        if slot.error is not None:
            raise slot.error
        if self._idle.get(program_id) is not slot:
            raise RuntimeError("program no longer idle")

    def _take(self, key: str) -> _Reservation | None:
        slot = self._idle.pop(key, None)
        if slot is not None and slot.timer is not None:
            slot.timer.cancel()
        return slot

    def _release(self, slot: _Reservation) -> None:
        self._closing.add(slot.task)
        slot.task.add_done_callback(self._closing.discard)
        slot.release.set()
        if not slot.ready.is_set():
            _ = slot.task.cancel()
            slot.ready.set()

    def _retire(self, key: str) -> None:
        slot = self._take(key)
        if slot is not None:
            self._release(slot)

    async def drain(self) -> None:
        for key in tuple(self._idle):
            self._retire(key)
        if self._closing:
            _ = await asyncio.gather(*self._closing, return_exceptions=True)

    @staticmethod
    def _check_owner(program: SandboxProgram, store: ProgramStore, worker: ProgramWorker) -> None:
        if worker.scope != store.scope or worker.scope != program_scope(program.company_id):
            raise ValueError("reservation belongs to another company")

    async def _hold(
        self, slot: _Reservation, program: SandboxProgram, store: ProgramStore, worker: ProgramWorker,
    ) -> None:
        key = program.program_id
        try:
            # Отмена прогрева не освобождает физический слот мгновенно.
            # Пока узел завершает предыдущие попытки, резерв можно вытеснить без старта VM.
            if self._idle.get(key) is slot and self._closing:
                _ = await asyncio.wait(tuple(self._closing))
            await deliver_image(store, worker, program.manifest_digest, program.architecture)
            async with worker.reserve(program.manifest_digest, build=False, timeout=600) as attempt:
                slot.attempt = attempt
                if self._idle.get(key) is slot:
                    slot.timer = asyncio.get_running_loop().call_later(self._ttl, self._retire, key)
                slot.ready.set()
                _ = await slot.release.wait()
        except Exception as exc:
            slot.error = exc
            logger.warning("sandbox.reservation.failed", program_id=key, reason=type(exc).__name__)
        finally:
            if self._idle.get(key) is slot:
                _ = self._take(key)
            slot.ready.set()

    def _start(self, program: SandboxProgram, store: ProgramStore, worker: ProgramWorker) -> _Reservation:
        if self._closed:
            raise RuntimeError("sandbox pool closed")
        slot = _Reservation()
        slot.task = self._group.create_task(
            self._hold(slot, program, store, worker), context=Context(), name=f"program-{program.program_id}",
        )
        return slot

    def warm(self, program: SandboxProgram, store: ProgramStore, worker: ProgramWorker) -> None:
        self._check_owner(program, store, worker)
        key = program.program_id
        if self._closed or self._active or key in self._idle:
            return
        if len(self._idle) >= self._limit:
            self._retire(next(iter(self._idle)))
        self._idle[key] = self._start(program, store, worker)

    def replenish(
        self, program: SandboxProgram, store: ProgramStore, worker: ProgramWorker, *, hot: bool,
    ) -> None:
        """Восполняем готовый резерв сразу, холодный старт прогреваем при повторном спросе."""
        now = asyncio.get_running_loop().time()
        key = program.program_id
        last = self._recent.pop(key, None)
        if len(self._recent) >= self._limit:
            del self._recent[next(iter(self._recent))]
        self._recent[key] = now
        if hot or (last is not None and now - last <= self._ttl):
            self.warm(program, store, worker)

    @asynccontextmanager
    async def reserve(
        self, program: SandboxProgram, store: ProgramStore, worker: ProgramWorker,
    ) -> AsyncGenerator[tuple[ProgramAttempt, bool]]:
        self._check_owner(program, store, worker)
        slot = self._take(program.program_id)
        if slot is None:
            if self._idle:
                self._retire(next(iter(self._idle)))
            slot = self._start(program, store, worker)
        hot = slot.ready.is_set()
        self._active += 1
        try:
            _ = await slot.ready.wait()
            if slot.error is not None:
                raise slot.error
            if slot.attempt is None or slot.task.done():
                raise RuntimeError("reservation closed")
            yield slot.attempt, hot
        finally:
            self._active -= 1
            self._release(slot)
            if slot.attempt is None or not slot.attempt.result_received:
                _ = await asyncio.gather(slot.task, return_exceptions=True)
        if slot.error is not None:
            raise slot.error
