"""Живой тайминг: exclusive фикстур, ярлык эпизода и строка на контроллере."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

import pytest

from core.types import JsonValue, parse_json_object
from scripts.testing.inventory import PytestInventory, Receipt, verify_pytest
from scripts.testing.timing_report import resolve_merged
from tests.scripts.pytest_probe import run_pytest_probe
from tests.timing.episodes import WorkerSnapshot, classify_episode
from tests.timing.measure import (
    ExclusiveStack,
    FixtureSpan,
    TimingThresholds,
    format_timing_line,
    unattributed_seconds,
)
from tests.timing.pg_snapshot import (
    lock_summary,
    parse_lock_row,
    require_test_base_dsn,
    waiting_rows,
)
from tests.timing.report import (
    FixtureTotalsRow,
    load_merged,
    merge_fixture_rows,
    render_text,
)

_THRESHOLDS = TimingThresholds(fixture_s=0.25, setup_s=1.0, live_s=5.0)


def test_nested_fixture_exclusive_sums_to_parent_elapsed() -> None:
    stack = ExclusiveStack()
    stack.enter()
    stack.enter()
    stack.enter()
    grandchild_s = stack.exit(1.0)
    child_s = stack.exit(3.0)
    parent_s = stack.exit(10.0)
    assert grandchild_s == 1.0
    assert child_s == 2.0
    assert parent_s == 7.0
    assert grandchild_s + child_s + parent_s == 10.0
    assert stack.depth == 0


def test_sibling_fixtures_do_not_subtract() -> None:
    stack = ExclusiveStack()
    stack.enter()
    first_s = stack.exit(1.0)
    stack.enter()
    second_s = stack.exit(2.5)
    assert first_s == 1.0
    assert second_s == 2.5


def test_exclusive_below_elapsed_raises() -> None:
    stack = ExclusiveStack()
    stack.enter()
    stack.enter()
    _ = stack.exit(5.0)
    with pytest.raises(RuntimeError, match="fixture exclusive"):
        _ = stack.exit(4.0)


def test_unattributed_setup_is_phase_minus_exclusive() -> None:
    assert unattributed_seconds(1.2, 1.0) == pytest.approx(0.2)
    with pytest.raises(RuntimeError, match="exceeds phase"):
        _ = unattributed_seconds(1.0, 1.2)


def test_timing_line_names_only_slow_fixtures() -> None:
    line = format_timing_line(
        worker="gw3",
        nodeid="tests/networkle/test_x.py::test_x",
        setup_s=12.4,
        call_s=0.21,
        teardown_s=0.05,
        spans=[
            FixtureSpan("service_processes", "session", "setup", 11.1),
            FixtureSpan("unique_id", "function", "setup", 0.01),
        ],
        unattributed_setup_s=1.29,
        thresholds=_THRESHOLDS,
    )
    assert line.startswith("timing gw3 setup=12.40s call=0.21s teardown=0.05s ")
    assert "service_processes:11.10s:setup:session" in line
    assert "unique_id" not in line
    assert "unattributed=1.29s" in line


def test_fast_test_line_has_no_fixture_list() -> None:
    line = format_timing_line(
        worker="master",
        nodeid="tests/test_timing.py::test_fast",
        setup_s=0.02,
        call_s=0.01,
        teardown_s=0.0,
        spans=[FixtureSpan("unique_id", "function", "setup", 0.01)],
        unattributed_setup_s=0.01,
        thresholds=_THRESHOLDS,
    )
    assert "fixtures=" not in line
    assert "unattributed=" not in line


def test_convoy_wins_over_idle_queue() -> None:
    snapshots = [
        _worker("gw0", "setup", 8.0),
        _worker("gw1", "setup", 6.0),
        _worker("gw2", "idle", 9.0),
    ]
    assert (
        classify_episode(
            snapshots, dist="load", tests_remaining=4, live_seconds=5.0
        )
        == "setup_convoy"
    )


def test_idle_workers_on_load_are_scheduler_hold() -> None:
    snapshots = [
        _worker("gw0", "call", 12.0),
        _worker("gw1", "idle", 12.0),
    ]
    assert (
        classify_episode(
            snapshots, dist="load", tests_remaining=3, live_seconds=5.0
        )
        == "scheduler_hold"
    )
    assert (
        classify_episode(
            snapshots, dist="loadfile", tests_remaining=3, live_seconds=5.0
        )
        == "loadfile_tail"
    )


def test_one_slow_worker_without_idle_is_self_slow() -> None:
    snapshots = [
        _worker("gw0", "setup", 9.0, fixture_name="networkle_client"),
        _worker("gw1", "call", 0.4),
    ]
    assert (
        classify_episode(
            snapshots, dist="load", tests_remaining=10, live_seconds=5.0
        )
        == "self_slow"
    )


def test_fast_phases_have_no_episode() -> None:
    assert (
        classify_episode(
            [_worker("gw0", "call", 0.2)],
            dist="load",
            tests_remaining=1,
            live_seconds=5.0,
        )
        is None
    )


def test_merge_fixture_rows_sums_workers_and_keeps_max() -> None:
    merged = merge_fixture_rows(
        [
            _fixture_row("networkle_client", "function", count=2, setup_sum_s=1.0, setup_max_s=0.7),
            _fixture_row("networkle_client", "function", count=1, setup_sum_s=0.5, setup_max_s=0.5),
        ]
    )
    assert merged == [
        _fixture_row("networkle_client", "function", count=3, setup_sum_s=1.5, setup_max_s=0.7)
    ]


def test_lock_row_marks_ungranted_advisory_as_waiter() -> None:
    row = parse_lock_row(
        "platform_shared",
        {
            "pid": 7,
            "state": "active",
            "wait_event_type": "Lock",
            "wait_event": "advisory",
            "xact_seconds": Decimal("1.5"),
            "query_preview": "SELECT pg_advisory_lock(1)",
            "locktype": "advisory",
            "mode": "ExclusiveLock",
            "granted": False,
        },
    )
    assert waiting_rows([row]) == [row]
    assert row["xact_seconds"] == pytest.approx(1.5)
    assert lock_summary(row).startswith("WAIT ")
    row["blocking_pids"] = [13]
    assert lock_summary(row) == (
        "BLOCKED db=platform_shared pid=7 blocked_by=[13] wait=advisory "
        "lock=advisory mode=ExclusiveLock xact=1.50s"
    )


def test_snapshot_dsn_rejects_non_test_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "DATABASE__SHARED_URL",
        "postgresql://platform_user:admin@localhost:5432/platform_shared",
    )
    with pytest.raises(RuntimeError, match="54322"):
        _ = require_test_base_dsn()


def test_report_script_renders_explicit_directory(tmp_path: Path) -> None:
    document = {
        "dist": "load",
        "coverage": "unset",
        "workers_requested": "2",
        "directory": str(tmp_path),
        "workers": ["gw0"],
        "fixtures": [
            _fixture_row("slow_resource", "function", count=1, setup_sum_s=0.4, setup_max_s=0.4)
        ],
        "tests": [
            {
                "nodeid": "test_slow_fixture.py::test_uses_slow_resource",
                "worker": "gw0",
                "setup_s": 0.4,
                "call_s": 0.01,
                "teardown_s": 0.4,
            },
            {"nodeid": "boundary", "worker": "gw0", "setup_s": 20.0, "call_s": 2.0, "teardown_s": 0.1},
            {"nodeid": "short", "worker": "gw0", "setup_s": 0.1, "call_s": 2.1, "teardown_s": 0.1},
            {"nodeid": "long", "worker": "gw0", "setup_s": 0.1, "call_s": 61.0, "teardown_s": 0.1},
            {"nodeid": "no_call", "worker": "gw0", "setup_s": 0.1, "call_s": None, "teardown_s": None},
        ],
        "episodes": [],
        "waits": [{
            "resource": "window", "waiting": "gw1", "held_by": "gw0",
            "seconds": 0.84, "acquired": True,
        }],
    }
    _ = (tmp_path / "merged.json").write_text(
        json.dumps(document), encoding="utf-8"
    )
    text = render_text(load_merged(str(resolve_merged(tmp_path))))
    assert "slow_resource" in text
    assert "episodes: none" in text
    assert "calls >2s=2/4 >10s=1 >60s=1 worker_seconds=63.10" in text
    assert text.index("call 61.00s gw0 long") < text.index("call 2.10s gw0 short")
    assert "resource waits=1 worker_seconds=0.84" in text
    assert "waiting=gw1 held_by=gw0" in text
    assert "dist=load" in text


@pytest.mark.parametrize("workers", [0, 1])
def test_plugin_prints_slow_fixture_during_run(tmp_path: Path, workers: int) -> None:
    timing_dir = tmp_path / "timing"
    test_file = tmp_path / "test_slow_fixture.py"
    _ = test_file.write_text(
        """import time

import pytest


from tests.sandbox.evidence import guest_phase


@pytest.fixture
def slow_resource(request) -> str:
    with guest_phase(request, "warm"):
        time.sleep(0.35)
    yield "ready"
    time.sleep(0.35)


@pytest.fixture
def fast_resource() -> str:
    return "fast"


def test_uses_slow_resource(slow_resource: str, request) -> None:
    assert slow_resource == "ready"
    with pytest.raises(RuntimeError), guest_phase(request, "validate"):
        raise RuntimeError("validation stopped")


def test_uses_fast_resource(fast_resource: str, subtests: pytest.Subtests) -> None:
    for index, letter in enumerate("fast"):
        with subtests.test(index=index):
            assert fast_resource[index] == letter
""",
        encoding="utf-8",
    )
    output = run_pytest_probe(
        test_file, "tests.timing.plugin", workers=workers, subtests=4,
        env={"PLATFORM_TEST_TIMING": "1", "PLATFORM_TEST_TIMING_DIR": str(timing_dir)},
    )
    report = ElementTree.parse(tmp_path / "report" / "junit.xml")
    for phase in ("warm", "validate"):
        metric, = report.findall(f".//property[@name='guest_seconds.{phase}']")
        assert float(metric.attrib["value"]) >= (0.3 if phase == "warm" else 0)
    assert "slow_resource:" in output
    assert "fixtures=fast_resource" not in output
    assert sum("timing " in line and "test_uses_fast_resource" in line for line in output.splitlines()) == 1
    slow_line = next(
        line
        for line in output.splitlines()
        if "timing " in line and "test_uses_slow_resource" in line
    )
    setup_s = _phase_seconds(slow_line, "setup")
    teardown_s = _phase_seconds(slow_line, "teardown")
    assert setup_s >= 0.3
    assert teardown_s >= 0.3
    assert ":setup:function" in slow_line
    assert ":teardown:function" in slow_line
    document = parse_json_object(
        (timing_dir / "merged.json").read_text(encoding="utf-8"),
        "merged.json",
    )
    assert document["workers"] == (["gw0"] if workers else ["master"])
    assert document["dist"] == ("load" if workers else "no")
    fixtures = document["fixtures"]
    assert isinstance(fixtures, list)
    slow = next(_fixture_object(row) for row in fixtures if _fixture_name(row) == "slow_resource")
    assert _fixture_float(slow, "setup_max_s") >= 0.3
    assert _fixture_float(slow, "teardown_max_s") >= 0.3
    assert _fixture_text(slow, "scope") == "function"


def _worker(
    worker: str,
    phase: str,
    age_s: float,
    *,
    fixture_name: str = "",
) -> WorkerSnapshot:
    return WorkerSnapshot(
        worker=worker,
        phase=phase,
        age_s=age_s,
        fixture_name=fixture_name,
        scope="function" if fixture_name else "",
        nodeid=f"tests/test_timing.py::test_{worker}",
    )


def _fixture_row(
    name: str,
    scope: str,
    *,
    count: int,
    setup_sum_s: float,
    setup_max_s: float,
) -> FixtureTotalsRow:
    return FixtureTotalsRow(
        name=name,
        scope=scope,
        count=count,
        setup_sum_s=setup_sum_s,
        setup_max_s=setup_max_s,
        teardown_sum_s=0.0,
        teardown_max_s=0.0,
    )


def _fixture_object(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise AssertionError(f"fixture row must be an object, got {value!r}")
    return value


def _fixture_name(value: JsonValue) -> str:
    return _fixture_text(_fixture_object(value), "name")


def _fixture_text(row: dict[str, JsonValue], field: str) -> str:
    value = row[field]
    if not isinstance(value, str):
        raise AssertionError(f"{field} must be str, got {value!r}")
    return value


def _fixture_float(row: dict[str, JsonValue], field: str) -> float:
    value = row[field]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise AssertionError(f"{field} must be a number, got {value!r}")
    return float(value)


def _phase_seconds(line: str, phase: str) -> float:
    token = f"{phase}="
    start = line.index(token) + len(token)
    end = line.index("s", start)
    return float(line[start:end])


def test_idle_after_last_dispatch_is_not_scheduler_hold() -> None:
    snapshots = [_worker("gw0", "call", 8.0), _worker("gw1", "idle", 7.0)]
    assert classify_episode(
        snapshots, dist="load", tests_remaining=1, live_seconds=5.0,
    ) == "self_slow"


def test_interleave_separates_scarce_resources_without_dropping_parameters() -> None:
    from tests.scheduling import interleave

    regular = [f"case[{i}]" for i in range(12)]
    guests = [f"vm[{i}]" for i in range(4)]
    entries = [("regular", node) for node in regular] + [("sandbox", node) for node in guests]
    items = interleave(entries, workers=2, sandbox_slots=2)
    assert interleave(entries, workers=4, sandbox_slots=2) == guests + regular
    assert items[::4] == guests
    assert [item for item in items if item not in guests] == regular


async def test_postgres_wait_names_the_actual_blocker() -> None:
    import asyncio
    import time
    from contextlib import AsyncExitStack

    from core.db.postgres_service_databases import open_postgres_connection
    from tests.timing.pg_snapshot import take_lock_snapshot

    dsn = require_test_base_dsn()
    async with AsyncExitStack() as stack:
        holder = await open_postgres_connection(dsn, command_timeout=10)
        stack.push_async_callback(holder.close)
        reader = await open_postgres_connection(dsn, command_timeout=10)
        stack.push_async_callback(reader.close)
        pid = holder.get_server_pid()
        sql = "SELECT pg_advisory_xact_lock($1::bigint)"
        async with asyncio.TaskGroup() as group:
            async with holder.transaction():
                _ = await holder.execute(sql, pid)
                _ = group.create_task(reader.execute(sql, pid))
                async with asyncio.timeout(5):
                    while True:
                        snapshot = await asyncio.to_thread(take_lock_snapshot, taken_wall=time.time())
                        rows = waiting_rows(snapshot["rows"])
                        if any(row["pid"] == reader.get_server_pid() and pid in row["blocking_pids"] for row in rows):
                            break
                        await asyncio.sleep(0.02)


@pytest.mark.parametrize("persistent", [False, True])
def test_snapshot_retries_only_one_read(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, persistent: bool,
) -> None:
    from tests.timing import plugin
    from tests.timing.pg_snapshot import LockSnapshot

    attempts: list[float] = []

    def read(*, now: float, period: float) -> LockSnapshot:
        attempts.append(now)
        if persistent or len(attempts) == 1:
            raise TimeoutError("snapshot deadline")
        return LockSnapshot(taken_wall=now, rows=[], truncated=False)

    monkeypatch.setattr(plugin, "monitor_snapshot", read)
    controller = plugin._LiveController(request.config, request.session)
    controller._shift_episode("self_slow", [_worker("gw0", "call", 8.0)], 100.0)
    if persistent:
        with pytest.raises(TimeoutError, match="snapshot deadline"):
            controller._maybe_snapshot(100.0)
    else:
        controller._maybe_snapshot(100.0)
        assert controller._episode is not None
        assert controller._episode["snapshots"] == [
            {"taken_wall": attempts[-1], "rows": [], "truncated": False},
        ]
    assert len(attempts) == 2 and attempts[1] > attempts[0]


def test_monitor_failure_preserves_completed_test_evidence(tmp_path: Path) -> None:
    probe = tmp_path / "test_diagnostics.py"
    _ = probe.write_text(
        "from tests.timing import plugin\n"
        "def test_recorded():\n"
        "    plugin._runtime._store_failure(TimeoutError('snapshot deadline'))\n"
    )
    output = run_pytest_probe(
        probe, "tests.timing.plugin", expected_exit=pytest.ExitCode.TESTS_FAILED,
        env={"PLATFORM_TEST_TIMING": "1", "PLATFORM_TEST_TIMING_DIR": str(tmp_path / "timing")},
    )
    assert "timing failed: TimeoutError: snapshot deadline" in output
    assert "1 passed" in output
    report = tmp_path / "report"
    receipt = Receipt.model_validate_json((report / "results.json").read_bytes(), strict=True)
    assert not receipt.complete and receipt.executed == receipt.collected == 1
    assert not receipt.failed and not receipt.missing
    assert 'name="test_recorded"' in (report / "junit.xml").read_text()
    inventory = PytestInventory.model_validate_json((report / "inventory.json").read_bytes(), strict=True)
    with pytest.raises(ValueError, match="Incomplete pytest results"):
        verify_pytest(tmp_path, report, inventory)


async def test_diagnostic_controllers_share_one_cluster_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import fcntl
    import time

    from scripts.testing.resources import RESOURCE_DIR
    from tests.timing.pg_snapshot import monitor_snapshot

    monkeypatch.setenv(RESOURCE_DIR, str(tmp_path))
    now = time.time()
    with (tmp_path / "pg-waits.lock").open("a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX)
        assert await asyncio.to_thread(monitor_snapshot, now=now, period=2) is None
    first = await asyncio.to_thread(monitor_snapshot, now=now, period=2)
    assert first is not None
    assert await asyncio.to_thread(monitor_snapshot, now=now + 1, period=2) == first
    fresh = await asyncio.to_thread(monitor_snapshot, now=now + 3, period=2)
    assert fresh is not None and fresh["taken_wall"] == now + 3
