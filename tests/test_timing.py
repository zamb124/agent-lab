"""Живой тайминг: exclusive фикстур, ярлык эпизода и строка на контроллере."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from core.types import JsonValue, parse_json_object
from scripts.testing.timing_report import resolve_merged
from tests.timing.episodes import WorkerSnapshot, classify_episode
from tests.timing.measure import (
    ExclusiveStack,
    FixtureSpan,
    TimingThresholds,
    format_timing_line,
    unattributed_seconds,
)
from tests.timing.pg_snapshot import parse_lock_row, require_test_base_dsn, waiting_rows
from tests.timing.report import (
    FixtureTotalsRow,
    load_merged,
    merge_fixture_rows,
    render_text,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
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
        nodeid="tests/crm/test_x.py::test_x",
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
        _worker("gw0", "setup", 9.0, fixture_name="crm_client"),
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
            _fixture_row("crm_client", "function", count=2, setup_sum_s=1.0, setup_max_s=0.7),
            _fixture_row("crm_client", "function", count=1, setup_sum_s=0.5, setup_max_s=0.5),
        ]
    )
    assert merged == [
        _fixture_row("crm_client", "function", count=3, setup_sum_s=1.5, setup_max_s=0.7)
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
            }
        ],
        "episodes": [],
    }
    _ = (tmp_path / "merged.json").write_text(
        json.dumps(document), encoding="utf-8"
    )
    text = render_text(load_merged(str(resolve_merged(tmp_path))))
    assert "slow_resource" in text
    assert "episodes: none" in text
    assert "dist=load" in text


def test_plugin_prints_slow_fixture_during_run(tmp_path: Path) -> None:
    timing_dir = tmp_path / "timing"
    test_file = tmp_path / "test_slow_fixture.py"
    _ = test_file.write_text(
        """import time

import pytest


@pytest.fixture
def slow_resource() -> str:
    time.sleep(0.35)
    yield "ready"
    time.sleep(0.35)


@pytest.fixture
def fast_resource() -> str:
    return "fast"


def test_uses_slow_resource(slow_resource: str) -> None:
    assert slow_resource == "ready"


def test_uses_fast_resource(fast_resource: str, subtests: pytest.Subtests) -> None:
    for index, letter in enumerate("fast"):
        with subtests.test(index=index):
            assert fast_resource[index] == letter
""",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PLATFORM_TEST_TIMING"] = "1"
    env["PLATFORM_TEST_TIMING_DIR"] = str(timing_dir)
    for name in (
        "PYTEST_XDIST_WORKER",
        "PYTEST_XDIST_WORKER_COUNT",
        "PYTEST_XDIST_TESTRUNUID",
    ):
        _ = env.pop(name, None)
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--noconftest",
            "--rootdir",
            str(_REPO_ROOT),
            "--override-ini",
            "addopts=-q --tb=short --reruns 0",
            "-p",
            "tests.timing.plugin",
            str(test_file),
        ],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    output = completed.stdout + completed.stderr
    assert completed.returncode == 0, output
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
