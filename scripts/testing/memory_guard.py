"""Limit new work under memory pressure and preserve an emergency reserve."""

import asyncio
import os
import subprocess
import sys
from collections import deque
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import final

import psutil

from scripts.testing.processes import darwin_run_pids

DEVICE_MIB = 16 * 1024
SWAP_BUDGET_MIB = 4096
SWAP_WINDOW_SAMPLES = 16
HEAVY_PARALLEL_MIB = 24 * 1024


def _pressure() -> int | None:
    if sys.platform != "darwin":
        return None
    try:
        value = subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
            timeout=1, stderr=subprocess.DEVNULL,
        )
        return int(value)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


@dataclass(frozen=True)
class MemorySample:
    total_mib: int
    available_mib: int
    swap_mib: int
    pressure: int | None

    @property
    def reserve_mib(self) -> int:
        return max(1024, min(4096, self.total_mib // 12))

    def collection_slots(self) -> int:
        # Keep the warning headroom untouched. A full worker needs about
        # 1 GiB just to collect, plus coverage, fixtures and service overhead.
        slots = max(2, (self.available_mib - 2 * self.reserve_mib) // 2560)
        return min(slots, 3) if self.pressure in (2, 4) else slots


@dataclass(frozen=True)
class ProcessMemory:
    pid: int
    name: str
    rss_mib: int
    in_run: bool


def largest_processes(stack_pids: tuple[int, ...] = ()) -> list[ProcessMemory]:
    """Diagnostics only. Shared pages make summed RSS unsuitable for the guard."""
    try:
        if sys.platform == "darwin":
            # Never block the guard on a system-wide process table scan.
            children = darwin_run_pids(stack_pids)
            pids = children
        else:
            children = {child.pid for child in psutil.Process().children(recursive=True)}
            pids = psutil.pids()
    except (OSError, psutil.Error):
        return []
    children.update(stack_pids)
    children.add(os.getpid())
    owned: list[ProcessMemory] = []
    other: list[ProcessMemory] = []
    for pid in pids:
        try:
            process = psutil.Process(pid)
            rss = int(process.memory_info().rss) >> 20
            if rss >= 128:
                row = ProcessMemory(process.pid, process.name(), rss, process.pid in children)
                (owned if row.in_run else other).append(row)
        except (OSError, psutil.Error):
            continue
    for group in (owned, other):
        group.sort(key=lambda row: row.rss_mib, reverse=True)
    return owned[:5] + other[:5]


def sample_memory() -> MemorySample:
    ram = psutil.virtual_memory()
    return MemorySample(int(ram.total) >> 20, int(ram.available) >> 20, psutil.swap_memory().used >> 20, _pressure())


@dataclass
class MemoryGuard:
    low_samples: int = 0
    minimum_swap: int | None = None
    swap_growth_mib: int = 0
    recent_growth_mib: int = 0
    episode_growth_mib: int = 0
    episode_floor: int | None = None
    stable_samples: int = 0
    warning_samples: int = 0
    throttled: bool = False
    reduced_dispatch: bool = False
    dispatch_recovery_samples: int = 0
    serial_dispatch: bool = False
    recovered_samples: int = 0
    # Sixteen samples span about 30 s at the coordinator's two-second cadence.
    recent_swap: deque[int] = field(default_factory=lambda: deque(maxlen=SWAP_WINDOW_SAMPLES))

    def observe(self, sample: MemorySample) -> str | None:
        # Page cache is reclaimable. Never sum process RSS or charge an old
        # swap file to this run. Darwin reports normal=1, warning=2, critical=4.
        if self.minimum_swap is None or sample.swap_mib < self.minimum_swap:
            self.minimum_swap = sample.swap_mib
        remaining = sample.available_mib
        reserve = sample.reserve_mib
        critical = sample.pressure == 4 or remaining < reserve // 2
        warning = sample.pressure == 2
        tight = remaining < reserve * 2
        rising = bool(self.recent_swap) and sample.swap_mib > self.recent_swap[-1]
        self.recent_swap.append(sample.swap_mib)
        # A previous burst can stay in swap long after memory pressure clears.
        # Only rebase after a whole quiet window with adequate headroom.
        stable = sample.pressure in (None, 1) and not tight and not rising
        self.stable_samples = self.stable_samples + 1 if stable else 0
        if self.episode_floor is None or self.stable_samples >= SWAP_WINDOW_SAMPLES:
            self.episode_floor = sample.swap_mib
        self.episode_floor = min(self.episode_floor, sample.swap_mib)
        self.episode_growth_mib = sample.swap_mib - self.episode_floor
        growth = sample.swap_mib - self.minimum_swap
        swapping = growth >= SWAP_BUDGET_MIB
        recent_growth = sample.swap_mib - min(self.recent_swap)
        self.swap_growth_mib = growth
        self.recent_growth_mib = recent_growth
        # Slow down before reaching the reserve. Growth from the window
        # minimum persists even after swap has started falling.
        paging = recent_growth >= 1024
        self.warning_samples = self.warning_samples + 1 if warning else 0
        # Let active calls drain at the first OS warning, before the first
        # GiB is paged out. A stable warning alone need not serialize the tail.
        reduce_now = tight or paging or (
            warning and (self.warning_samples < SWAP_WINDOW_SAMPLES or remaining < reserve * 5 // 2 or recent_growth >= 256)
        )
        # macOS can stay at warning while fluctuating around the dispatch
        # threshold. Demand three good readings before refilling all workers
        # during a warning. A normal OS reading restores capacity immediately.
        if reduce_now or not warning or not self.reduced_dispatch:
            self.dispatch_recovery_samples = 0
            self.reduced_dispatch = reduce_now
        else:
            self.dispatch_recovery_samples += 1
            self.reduced_dispatch = self.dispatch_recovery_samples < 3
        # Rapid paging can exhaust the reserve before two more long calls
        # complete. Drain to a single dispatcher, with hysteresis on recovery.
        self.serial_dispatch = self.reduced_dispatch and (
            remaining < reserve * 3 // 2 or recent_growth >= SWAP_BUDGET_MIB // 2
            or (self.serial_dispatch and (paging or tight))
        )
        # Keep a backstop against continued heavy paging even when Darwin
        # counts inactive pages as available. Retained swap alone is harmless.
        runaway = warning and rising and paging and self.episode_growth_mib >= 2 * SWAP_BUDGET_MIB
        low = remaining < reserve or (remaining < reserve * 3 // 2 and (warning or swapping)) or runaway
        self.low_samples = self.low_samples + 1 if low else 0
        if warning or self.reduced_dispatch or critical:
            self.throttled = True
            self.recovered_samples = 0
        elif self.throttled:
            self.recovered_samples += 1
            if self.recovered_samples >= 3:
                self.throttled = False
        if not critical and self.low_samples < 3:
            return None
        if critical:
            cause = "критическое давление" if sample.pressure == 4 else "исчерпан аварийный запас"
        elif remaining < reserve:
            cause = "ниже резерва"
        elif remaining < reserve * 3 // 2 and (warning or swapping):
            cause = "малый запас при нагрузке"
        else:
            cause = "рост swap при предупреждении ОС"
        return (
            f"Нехватка памяти · доступно {remaining} из {sample.total_mib} МиБ"
            f" · swap {sample.swap_mib} МиБ · pressure {sample.pressure} · {cause}"
            f" · swap от минимума +{growth} МиБ, с восстановления +{self.episode_growth_mib} МиБ"
            f", за последние замеры +{recent_growth} МиБ"
        )


@final
class BackgroundSlots:
    """Give pytest and its prerequisites priority over independent checks."""

    def __init__(self, initial: MemorySample | None = None) -> None:
        self._changed = asyncio.Condition()
        self._active = 0
        self._heavy = 0
        self._full = initial is not None
        self._share_device = initial is None or initial.available_mib >= DEVICE_MIB + HEAVY_PARALLEL_MIB
        self._limit_heavy = initial is not None and initial.available_mib < HEAVY_PARALLEL_MIB
        self._throttled = initial is not None and initial.pressure in (2, 4)
        self._pytest_running = False
        self._device_capacity = 0
        self._devices = 0

    @property
    def checks_deferred(self) -> bool:
        return self._pytest_running and self._throttled

    @property
    def devices_deferred(self) -> bool:
        return (
            (not self._share_device and self._heavy > 0)
            or (self._pytest_running and (self._throttled or self._devices >= self._device_capacity))
        )

    async def pytest_running(self, running: bool) -> None:
        async with self._changed:
            self._pytest_running = running
            self._changed.notify_all()

    async def throttle(self, enabled: bool, *, available_mib: int = 0) -> None:
        async with self._changed:
            capacity = available_mib // DEVICE_MIB
            limit_heavy = self._full and available_mib < HEAVY_PARALLEL_MIB
            share_device = not self._full or available_mib >= DEVICE_MIB + HEAVY_PARALLEL_MIB
            if (self._throttled, self._device_capacity, self._limit_heavy, self._share_device) != (
                enabled, capacity, limit_heavy, share_device,
            ):
                self._share_device = share_device
                self._limit_heavy = limit_heavy
                self._throttled = enabled
                self._device_capacity = capacity
                self._changed.notify_all()

    @asynccontextmanager
    async def slot(
        self, *, device: bool = False, independent: bool = False, heavy: bool = False,
    ) -> AsyncGenerator[None]:
        async with self._changed:
            _ = await self._changed.wait_for(
                lambda: (not device or not self.devices_deferred)
                and (not independent or not self.checks_deferred)
                and (not heavy or not self._limit_heavy or self._heavy == 0)
                and (not heavy or self._share_device or self._devices == 0)
                and (not self._throttled or self._active == 0)
            )
            self._active += 1
            self._devices += int(device)
            self._heavy += int(heavy)
        try:
            yield
        finally:
            async with self._changed:
                self._active -= 1
                self._devices -= int(device)
                self._heavy -= int(heavy)
                self._changed.notify_all()
