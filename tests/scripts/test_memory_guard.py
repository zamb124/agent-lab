import asyncio
from pathlib import Path

import pytest

from scripts.testing.memory_guard import MemoryGuard, MemorySample


def test_pressure_and_reserve() -> None:
    guard = MemoryGuard()
    healthy = MemorySample(49152, 24000, 8000, 1)
    warning = MemorySample(49152, 8000, 8200, 2)
    assert guard.observe(healthy) is None
    for _ in range(2):
        assert guard.observe(warning) is None
    assert guard.observe(healthy) is None
    for _ in range(2):
        assert guard.observe(warning) is None
    assert guard.observe(warning)
    assert MemoryGuard().observe(MemorySample(49152, 9000, 2000, 4))
    assert MemoryGuard().observe(MemorySample(49152, 1500, 0, None))


def test_swap_growth_with_low_headroom() -> None:
    guard = MemoryGuard()
    assert guard.observe(MemorySample(49152, 6000, 16000, None)) is None
    for _ in range(2):
        assert guard.observe(MemorySample(49152, 6000, 21000, None)) is None
    assert guard.observe(MemorySample(49152, 6000, 21000, None))


async def test_memory_abort_preserves_cleanup_and_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing import run

    cleaned = asyncio.Event()

    async def workload(self: run.Run) -> int:
        try:
            await asyncio.sleep(15)
            return 0
        finally:
            await asyncio.sleep(0)
            cleaned.set()

    job = run.Run("router", reports=tmp_path)
    monkeypatch.setattr(run.Run, "_execute", workload)
    monkeypatch.setattr(run, "sample_memory", lambda: MemorySample(49152, 1400, 0, 4))
    with pytest.raises(asyncio.CancelledError):
        await job.execute()
    assert cleaned.is_set()
    assert job.status["memory"].startswith("FAILED")
    assert job.interrupted_by and "1400" in job.interrupted_by
    assert "1400" in (job.root / "memory.jsonl").read_text()
    assert "1400" in (job.root / "summary.json").read_text()


def test_collection_warning_throttles_and_recovers_without_abort() -> None:
    guard = MemoryGuard()
    # Full run on a 48 GiB Mac. Swap fell during collection.
    normal = MemorySample(49152, 11422, 1414, 1)
    assert guard.observe(MemorySample(49152, 24183, 1430, 1)) is None
    for available in (11348, 11037, 11027, 10947):
        assert guard.observe(MemorySample(49152, available, 1414, 2)) is None
        assert guard.throttled
    for _ in range(2):
        assert guard.observe(normal) is None
        assert guard.throttled
    assert guard.observe(MemorySample(49152, 11027, 1414, 2)) is None
    for _ in range(3):
        assert guard.observe(normal) is None
    assert not guard.throttled


def test_warning_with_swap_growth_still_stops_the_run() -> None:
    guard = MemoryGuard()
    assert guard.observe(MemorySample(49152, 18000, 8000, 1)) is None
    assert guard.observe(MemorySample(49152, 16000, 1000, 1)) is None
    warning = MemorySample(49152, 11027, 5200, 2)
    for _ in range(2):
        assert guard.observe(warning) is None
    assert guard.observe(warning)


async def test_warning_drains_checks_and_recovery_releases_waiters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.testing.run import Run

    job = Run("", reports=tmp_path)
    job.audit_slots = asyncio.Semaphore(3)
    entered = [asyncio.Event() for _ in range(4)]
    release = [asyncio.Event() for _ in range(4)]

    async def check(name: str, *_command: str) -> bool:
        index = int(name)
        entered[index].set()
        return await release[index].wait()

    monkeypatch.setattr(job, "step", check)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        first = tasks.create_task(job.audit("0"))
        second = tasks.create_task(job.audit("1"))
        _ = await entered[0].wait()
        _ = await entered[1].wait()
        await job.background.throttle(True)
        _ = tasks.create_task(job.audit("2"))
        release[0].set()
        await first
        assert not entered[2].is_set()
        release[1].set()
        await second
        _ = await entered[2].wait()
        _ = tasks.create_task(job.audit("3"))
        await asyncio.sleep(0)
        assert not entered[3].is_set()
        await job.background.throttle(False)
        _ = await entered[3].wait()
        release[2].set()
        release[3].set()


async def test_cancelled_owner_releases_throttled_slot() -> None:
    from scripts.testing.memory_guard import BackgroundSlots

    slots = BackgroundSlots()
    await slots.throttle(True)
    active = asyncio.Event()

    async def own() -> None:
        async with slots.slot():
            active.set()
            _ = await asyncio.Event().wait()

    async with asyncio.timeout(5):
        owner = asyncio.create_task(own())
        _ = await active.wait()
        assert owner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await owner
        async with slots.slot():
            assert owner.cancelled()


def test_swap_plateau_is_not_sustained_growth() -> None:
    guard = MemoryGuard()
    # The low point was 945 MiB more than a minute before the iOS build.
    assert guard.observe(MemorySample(49152, 9181, 945, 2)) is None
    for _ in range(16):
        assert guard.observe(MemorySample(49152, 11623, 1873, 2)) is None
    for swap in (1924, 2122, 2261, 2253, 2319, 2911, 3303, 3366, 3524, 3744, 4135, 4544, 4544, 4528, 4528):
        assert guard.observe(MemorySample(49152, 8800, swap, 2)) is None
    for available, swap in ((8719, 5141), (9735, 5133), (9894, 5133)):
        assert guard.observe(MemorySample(49152, available, swap, 2)) is None
        assert guard.throttled
    for swap in (5300, 5450):
        assert guard.observe(MemorySample(49152, 9700, swap, 2)) is None
    assert guard.observe(MemorySample(49152, 9600, 5600, 2))


@pytest.mark.parametrize("recover", [True, False])
async def test_device_waits_for_headroom_or_pytest_exit(tmp_path: Path, recover: bool) -> None:
    from scripts.testing.resources import RESOURCE_DIR, startup
    from scripts.testing.run import Run

    job = Run("", reports=tmp_path)
    job.env[RESOURCE_DIR] = str(tmp_path)
    with startup(tmp_path, "pytest-dispatch"):
        pass
    stopped = asyncio.Event()
    queued = asyncio.Event()
    admitted = asyncio.Event()

    async def controller() -> None:
        _ = await stopped.wait()

    async def device() -> None:
        _ = await job.devices_ready.wait()
        queued.set()
        async with job.native_slot("ios-resume", device=True):
            admitted.set()

    await job.background.throttle(True, available_mib=9894)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        python = tasks.create_task(controller())
        _ = tasks.create_task(job.release_devices(python))
        _ = tasks.create_task(device())
        _ = await queued.wait()
        assert not admitted.is_set()
        assert "устройства ждут" in await job.progress_line(job.started)
        # A waiting device must not occupy the one remaining audit slot.
        async with job.background.slot():
            assert not admitted.is_set()
        if recover:
            await job.background.throttle(False, available_mib=11027)
            assert job.background.devices_deferred
            await job.background.throttle(False, available_mib=20000)
        else:
            stopped.set()
        _ = await admitted.wait()
        assert python.done() is not recover
        stopped.set()
    assert not job.native_waiting and not job.native_owners


async def test_queued_device_rechecks_pressure_after_previous_case(tmp_path: Path) -> None:
    from scripts.testing.run import Run

    job = Run("", reports=tmp_path)
    job.native_slots = asyncio.Semaphore(1)
    await job.background.pytest_running(True)
    await job.background.throttle(False, available_mib=20000)
    queued = asyncio.Event()
    admitted = asyncio.Event()

    async def second() -> None:
        queued.set()
        async with job.native_slot("ios-resume", device=True):
            admitted.set()

    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        async with job.native_slot("android-resume", device=True):
            _ = tasks.create_task(second())
            _ = await queued.wait()
            await job.background.throttle(True, available_mib=9894)
        await asyncio.sleep(0)
        assert not admitted.is_set()
        await job.background.pytest_running(False)
        _ = await admitted.wait()


def test_small_swap_increments_after_long_plateau_do_not_abort() -> None:
    guard = MemoryGuard()
    assert guard.observe(MemorySample(49152, 10714, 4183, 2)) is None
    for swap in range(4300, 8300, 100):
        assert guard.observe(MemorySample(49152, 10000, swap, 2)) is None
    for _ in range(18):
        assert guard.observe(MemorySample(49152, 9700, 8561, 2)) is None
    for available, swap in ((8899, 8570), (8786, 8676), (8936, 8697)):
        assert guard.observe(MemorySample(49152, available, swap, 2)) is None
        assert guard.throttled
    assert guard.observe(MemorySample(49152, 8936, 8697, 4))


def test_full_coverage_budgets_the_whole_worker_pool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing.run import Run

    monkeypatch.setattr("os.process_cpu_count", lambda: 14)
    monkeypatch.setattr("os.sysconf", {"SC_PHYS_PAGES": 12 << 20, "SC_PAGE_SIZE": 4096}.__getitem__)
    monkeypatch.delenv("XDIST_WORKERS", raising=False)
    monkeypatch.setenv("WORKERS", "auto")
    job = Run("", reports=tmp_path)
    assert job.workers == 5 and job.env["WORKERS"] == "5"
    assert Run("tests/scripts", reports=tmp_path).workers == 7
    monkeypatch.setenv("WORKERS", "6")
    assert Run("", reports=tmp_path).workers == 6


def test_xdist_override_does_not_scale_service_or_build_pools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing.run import Run

    monkeypatch.setattr("os.process_cpu_count", lambda: 14)
    monkeypatch.setattr("os.sysconf", {"SC_PHYS_PAGES": 12 << 20, "SC_PAGE_SIZE": 4096}.__getitem__)
    monkeypatch.setenv("WORKERS", "auto")
    monkeypatch.setenv("XDIST_WORKERS", "10")
    job = Run("", reports=tmp_path)
    assert (job.workers, job.stack_workers, job.build_workers) == (10, 5, 4)
    assert job.env["WORKERS"] == "5" and job.env["CARGO_BUILD_JOBS"] == "2"
    assert "XDIST_WORKERS" not in job.env
    monkeypatch.setenv("WORKERS", "3")
    assert Run("tests/scripts", reports=tmp_path).env["WORKERS"] == "3"
    monkeypatch.setenv("XDIST_WORKERS", "auto")
    assert Run("tests/scripts", reports=tmp_path).workers == 3


@pytest.mark.parametrize("value", ["0", "-1", "1.5", "many"])
def test_invalid_xdist_count_is_rejected_before_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str,
) -> None:
    from scripts.testing.run import Run

    monkeypatch.setenv("XDIST_WORKERS", value)
    with pytest.raises(ValueError, match="XDIST_WORKERS"):
        _ = Run("", reports=tmp_path)
