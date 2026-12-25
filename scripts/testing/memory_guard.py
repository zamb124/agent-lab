"""Stop a managed run before macOS starts evicting workers or unresponsive apps."""

import asyncio
import subprocess
import sys
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import psutil

DEVICE_MIB = 16 * 1024
SWAP_BUDGET_MIB = 4096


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


def sample_memory() -> MemorySample:
    ram = psutil.virtual_memory()
    return MemorySample(ram.total >> 20, ram.available >> 20, psutil.swap_memory().used >> 20, _pressure())


@dataclass
class MemoryGuard:
    low_samples: int = 0
    minimum_swap: int | None = None
    throttled: bool = False
    recovered_samples: int = 0
    # Sixteen samples span about 30 s at the coordinator's two-second cadence.
    recent_swap: deque[int] = field(default_factory=lambda: deque(maxlen=16))

    def observe(self, sample: MemorySample) -> str | None:
        # Page cache is reclaimable. Never sum process RSS or charge an old
        # swap file to this run. Darwin reports normal=1, warning=2, critical=4.
        if self.minimum_swap is None or sample.swap_mib < self.minimum_swap:
            self.minimum_swap = sample.swap_mib
        remaining = sample.available_mib
        reserve = max(1024, min(4096, sample.total_mib // 12))
        critical = sample.pressure == 4 or remaining < reserve // 2
        warning = sample.pressure == 2
        tight = remaining < reserve * 2
        rising = bool(self.recent_swap) and sample.swap_mib > self.recent_swap[-1]
        self.recent_swap.append(sample.swap_mib)
        growth = sample.swap_mib - self.minimum_swap
        swapping = growth >= SWAP_BUDGET_MIB
        recent_growth = sample.swap_mib - min(self.recent_swap)
        rapid = recent_growth >= SWAP_BUDGET_MIB
        # With headroom, retained swap from an earlier spike is not ongoing
        # eviction. Keep the cumulative limit for low RAM and a runaway backstop.
        # Three small page-outs after a long plateau must not abort a suite.
        # Require at least 256 MiB of new swap in the window for this signal.
        sustained = swapping and rising and recent_growth >= 256
        worsening = rapid or sustained or growth >= 2 * SWAP_BUDGET_MIB
        low = remaining < reserve or (tight and (warning or swapping)) or (warning and worsening)
        self.low_samples = self.low_samples + 1 if low else 0
        if warning or tight or critical:
            self.throttled = True
            self.recovered_samples = 0
        elif self.throttled:
            self.recovered_samples += 1
            if self.recovered_samples >= 3:
                self.throttled = False
        if not critical and self.low_samples < 3:
            return None
        return (
            f"Нехватка памяти · доступно {remaining} из {sample.total_mib} МиБ"
            f" · swap {sample.swap_mib} МиБ · pressure {sample.pressure}"
        )


class BackgroundSlots:
    """Drain concurrent builds and checks to one on warning, without killing owners."""

    def __init__(self) -> None:
        self._changed = asyncio.Condition()
        self._active = 0
        self._throttled = False
        self._pytest_running = False
        self._device_capacity = 0
        self._devices = 0

    @property
    def devices_deferred(self) -> bool:
        return self._pytest_running and (self._throttled or self._devices >= self._device_capacity)

    async def pytest_running(self, running: bool) -> None:
        async with self._changed:
            self._pytest_running = running
            self._changed.notify_all()

    async def throttle(self, enabled: bool, *, available_mib: int = 0) -> None:
        async with self._changed:
            capacity = available_mib // DEVICE_MIB
            if (self._throttled, self._device_capacity) != (enabled, capacity):
                self._throttled = enabled
                self._device_capacity = capacity
                self._changed.notify_all()

    @asynccontextmanager
    async def slot(self, *, device: bool = False) -> AsyncIterator[None]:
        async with self._changed:
            _ = await self._changed.wait_for(
                lambda: (not device or not self.devices_deferred) and (not self._throttled or self._active == 0)
            )
            self._active += 1
            self._devices += int(device)
        try:
            yield
        finally:
            async with self._changed:
                self._active -= 1
                self._devices -= int(device)
                self._changed.notify_all()
