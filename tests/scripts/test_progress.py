"""Progress is advisory. Count a case once and never certify partial results."""

import json
import os
import sys
from pathlib import Path
from time import time

import pytest

from scripts.testing.evidence import Evidence
from scripts.testing.paths import write_json
from scripts.testing.progress import (
    BrowserProgress,
    PytestProgress,
    StackProgress,
    StressProgress,
    fraction,
)
from scripts.testing.resources import startup
from scripts.testing.run import Run
from scripts.testing.terminal import Terminal


def test_parallel_progress_names_slow_workers_oldest_first(tmp_path: Path) -> None:
    timing = tmp_path / "platform_test_timing_1"
    timing.mkdir()
    ids = [f"tests/test_demo.py::test_case[{i}]" for i in range(5)]
    Evidence(tmp_path).collect(ids)
    for i, seconds in enumerate((20, 1, 15, 30, 40)):
        write_json(timing / f"gw{i}.heartbeat.json", {
            "worker": f"gw{i}", "pid": os.getpid(), "nodeid": ids[i], "phase": "call",
            "scope": "", "fixture_name": "", "phase_started_wall": time() - seconds,
        })
    text = PytestProgress(tmp_path).read()
    assert text.index("gw4:call") < text.index("gw3:call") < text.index("gw0:call")
    assert "gw1" not in text and "gw2" not in text and "ещё 1" in text


def test_fraction_never_rounds_up_to_complete() -> None:
    assert fraction(0, 0) == "0/0"
    assert fraction(1, 19145) == "1/19145 (<0.1%)"
    assert fraction(128, 19142) == "128/19142 (0.6%)"
    assert fraction(19144, 19145) == "19144/19145 (99.9%)"
    assert fraction(4, 4) == "4/4 (100%)"


def test_stack_counts_only_required_ready_stages(tmp_path: Path) -> None:
    progress = StackProgress(tmp_path, frozenset({"infra", "ui-build"}))
    with startup(tmp_path, "chromium"), startup(tmp_path, "infra"):
        assert progress.read() == "0/2 (0%) · infra"
    with startup(tmp_path, "ui-build"):
        assert progress.read() == "1/2 (50%) · ui-build"
    assert progress.read() == "2/2 (100%)"


async def test_failed_stack_preserves_stage_and_error_after_cleanup(tmp_path: Path) -> None:
    run = Run("", reports=tmp_path)
    directory = tmp_path / "resources"
    directory.mkdir()
    run.progress["stack"] = StackProgress(directory, frozenset({"index-inference", "seed-flows"}))
    run.result("stack", "RUNNING")
    with pytest.raises(TimeoutError), startup(directory, "index-inference"):
        raise TimeoutError("private connection details")
    run.result("stack", "FAILED (1) stack.log")
    (directory / "index-inference.startup.json").unlink()
    directory.rmdir()
    failure = run.status["stack"]
    assert failure in await run.progress_line(run.started + 300)
    assert "0/2 (0%)" in failure and "index-inference (TimeoutError," in failure
    assert "private connection details" not in failure and "seed-flows" not in failure
    assert "index-inference (TimeoutError," in (run.root / "summary.json").read_text()


def test_parallel_progress_uses_unique_teardowns_and_partial_writes(tmp_path: Path) -> None:
    evidence = Evidence(tmp_path)
    progress = PytestProgress(tmp_path)
    assert progress.read() == "сбор тестов"
    evidence.collect(["tests/ui/a", "b", "c"])
    directory = tmp_path / "platform_test_timing_1"
    directory.mkdir()
    first = directory / "gw0.jsonl"
    second = directory / "gw1.jsonl"
    failed = '{"kind":"phase","nodeid":"tests/ui/a","phase":"call","outcome":"failed"}\n'
    done = '{"kind":"phase","nodeid":"tests/ui/a","phase":"teardown"}\n'
    _ = first.write_text(failed + done[:10])
    assert progress.read() == "0/3 (0%) · из них UI 0/1 (0%) · упало 1"
    with first.open("a") as stream:
        _ = stream.write(done[10:])
    _ = second.write_text(done + done.replace("tests/ui/a", "b") + done.replace("tests/ui/a", "unexpected"))
    expected = "2/3 (66.6%) · из них UI 1/1 (100%) · упало 1"
    assert progress.read() == progress.read() == expected
    assert not progress.damaged
    assert not (tmp_path / "results.json").exists()


def test_browser_sessions_are_unique_per_engine_and_file(tmp_path: Path) -> None:
    path = tmp_path / "touch.log"
    progress = BrowserProgress(path, {("chromium", "a.ts"), ("webkit", "a.ts")})
    done = "timing 1.002s Chromium FINISHED a.ts\n"
    _ = path.write_text(done * 2 + "timing 2.003s Webkit TEST_FINISHED a.ts\n")
    assert progress.read() == "сессии 1/2 (50%)"
    with path.open("a") as stream:
        _ = stream.write("timing LIVE Webkit a.ts waiting for page\n")
    assert progress.read() == "сессии 1/2 (50%) · webkit a.ts"
    with path.open("a") as stream:
        _ = stream.write("timing 2.006s Webkit FINISHED a.ts\n")
    assert progress.read() == "сессии 2/2 (100%)"


def test_live_progress_identifies_skips_waiter_and_owner(tmp_path: Path) -> None:
    Evidence(tmp_path).collect(["a", "b"])
    timing = tmp_path / "platform_test_timing_1"
    timing.mkdir()
    _ = (timing / "gw0.jsonl").write_text(
        '{"kind":"phase","nodeid":"a","phase":"setup","outcome":"skipped"}\n'
        + '{"kind":"phase","nodeid":"a","phase":"teardown","outcome":"passed"}\n'
    )
    write_json(timing / "case.waiting", {
        "resource": "catalog", "waiting": "gw1 pid=44 b", "held_by": "gw2 pid=45 c",
        "acquired": False, "seconds": 0,
    })
    assert PytestProgress(tmp_path).read() == "1/2 (50%) · пропущено 1 · gw1 ждёт catalog · владелец gw2"


async def test_pending_deliveries_are_visible_even_at_zero_lag(tmp_path: Path) -> None:
    from scripts.testing.stack import TaskiqGroup

    run = Run("k6", reports=tmp_path)
    run.result("k6-local-wait", "RUNNING")
    run.taskiq.observe("k6-local-wait", "flows_worker", TaskiqGroup(consumers=6, pending=12, lag=0), [
        {"consumer": "a", "id": "1-0", "idle_ms": 18250, "deliveries": 1},
        {"consumer": "b", "id": "2-0", "idle_ms": 3500, "deliveries": 1},
    ])
    line = await run.progress_line(run.started + 5)
    assert "k6-local-wait" in line and "выдано без подтверждения 12 · в очереди 0" in line
    assert "18с в выборке" in line
    run.taskiq.observe("k6-local-wait", "flows_worker", TaskiqGroup(consumers=6, pending=0, lag=0))
    assert "18с" not in await run.progress_line(run.started + 10)


def test_load_duration_is_not_a_task_success_rate(tmp_path: Path) -> None:
    path = tmp_path / "k6-smoke.log"
    _ = path.write_text("running (49.0s), 12/20 VUs, 9 complete and 0 interrupted iterations\na2a_async ↓ [ 100% ] 13/20 VUs 20s\n")
    progress = StressProgress(path)
    assert progress.read() == (
        "время профиля 100% · завершаются активные итерации · активных VU 12/20 · итераций завершено 9"
    )
    with path.open("a") as log:
        _ = log.write("running (50.0s), 00/20 VUs, 10 complete and 11 interrupted iterations\na2a_async ✓ [ 100% ] 11/20 VUs 20s\n")
    assert progress.read() == "время профиля 100% · активных VU 00/20 · итераций завершено 10 · прервано 11"


def test_k6_slice_requires_a_drained_queue_and_all_profiles(tmp_path: Path) -> None:
    run = Run("k6", reports=tmp_path)
    assert not run.paths and "TEST_LIVE_SCOPE" not in run.env
    run.status.update(dict.fromkeys(run.required, "OK"))
    assert run.finish() == 0
    for missing in ("k6-smoke", "k6-local-wait", "k6-hard-evidence"):
        del run.status[missing]
        assert run.finish() == 1
        run.status.update({missing: "OK", "overall": "OK"})


async def test_console_distinguishes_queued_blocked_and_active(tmp_path: Path) -> None:
    run = Run("", reports=tmp_path)
    _ = run.env.pop("WAIT_FOR_STACK", None)
    assert run.wait_for_stack
    run.result("stack-wait", "RUNNING")
    run.observe_stack_owner(42)
    run.gate_names = {"gate-a", "gate-b"}
    run.result("gate-a", "RUNNING")
    run.result("gate-a", "OK")
    queued = await run.progress_line(run.starts["stack-wait"] + 10)
    assert "ждём стенд · PID 42 · 10с" in queued and "1/2 (50%)" in queued
    run.env["WAIT_FOR_STACK"] = "0"
    assert not run.wait_for_stack
    run.result("stack-wait", "BLOCKED busy")
    blocked = await run.progress_line(run.started + 20)
    assert "pytest не запустится" in blocked and "WAIT_FOR_STACK=1" in blocked
    assert "ждём" not in blocked


@pytest.mark.parametrize(
    ("tty", "env", "enabled"),
    [
        (True, {}, True),
        (False, {}, False),
        (True, {"TERM": "dumb"}, False),
        (True, {"NO_COLOR": "1"}, False),
        (True, {"CI": "true"}, False),
    ],
)
def test_terminal_respects_output_destination(
    monkeypatch: pytest.MonkeyPatch, tty: bool, env: dict[str, str], enabled: bool,
) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: tty)
    for key in ("TERM", "NO_COLOR", "CI"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    terminal = Terminal.stdout()
    assert terminal.color is enabled
    line = terminal.step(1, "browser-evidence", "OK", checked=12)
    assert "12 PASSED" in line and ("\033[" in line) is enabled
    assert ("\033[" in terminal.counters(12, 1, 2)) is enabled


def test_missing_source_case_is_visible_even_when_all_collected_cases_finish(tmp_path: Path) -> None:
    from scripts.testing.inventory import PytestInventory, pytest_counts

    case, missing = "tests/test_sample.py::test_ok", "tests/test_sample.py::test_missing"
    inventory = PytestInventory(paths=(), sources={}, cases=[case, missing])
    node = f"{case}[param]"
    Evidence(tmp_path).collect([node])
    timing = tmp_path / "platform_test_timing_1"
    timing.mkdir()
    phase = {"kind": "phase", "nodeid": node, "phase": "teardown"}
    _ = (timing / "gw0.jsonl").write_text(json.dumps(phase) + "\n")
    live = PytestProgress(tmp_path, Terminal(color=True), inventory).read()
    assert "\033[1;31mне собрано 1\033[0m" in live
    assert "1 из 1 собранных" in live and missing in live and "100%" not in live
    counts = pytest_counts(tmp_path, None, inventory)
    assert counts and not counts.verified and counts.not_collected == [missing]
    assert "не собрано 1" in counts.describe() and "100%" not in counts.describe()


def test_progress_only_colors_successful_complete_cases(tmp_path: Path) -> None:
    from scripts.testing.evidence import SUCCESS

    evidence = Evidence(tmp_path)
    evidence.collect(["ok", "skipped", "broken", "subtest", "duplicate", "partial"])
    timing = tmp_path / "platform_test_timing_1"
    timing.mkdir()
    log = timing / "gw0.jsonl"

    def event(node: str, phase: str, outcome: str) -> str:
        return json.dumps({"kind": "phase", "nodeid": node, "phase": phase, "outcome": outcome}) + "\n"

    _ = log.write_text(
        "".join(event(node, *phase) for node in ("ok", "duplicate", "subtest") for phase in SUCCESS)
        + event("duplicate", "teardown", "passed")
        + event("skipped", "setup", "skipped") + event("skipped", "teardown", "passed")
        + event("broken", "setup", "passed") + event("broken", "call", "passed")
        + event("partial", "teardown", "passed")
    )
    _ = (tmp_path / "failures.jsonl").write_text('{"nodeid":"subtest","outcome":"failed"}\n')
    progress = PytestProgress(tmp_path, Terminal(color=True))
    first = progress.read()
    assert "5/6 (83.3%)" in first
    assert "\033[1;32m1 PASSED\033[0m" in first
    assert "\033[1;33m1 SKIPPED\033[0m" in first
    with log.open("a") as stream:
        _ = stream.write(event("broken", "teardown", "failed"))
    last = progress.read()
    assert "6/6 (100%)" in last and "\033[1;31m2 FAILED\033[0m" in last
    assert "1 PASSED" in last and progress.read() == last


def test_setup_error_is_counted_once_across_worker_and_controller(tmp_path: Path) -> None:
    Evidence(tmp_path).collect(["a", "b"])
    timing = tmp_path / "platform_test_timing_1"
    timing.mkdir()
    setup = '{"kind":"phase","nodeid":"a","phase":"setup","outcome":"failed"}\n'
    _ = (timing / "gw0.jsonl").write_text(setup)
    _ = (tmp_path / "failures.jsonl").write_text(
        setup + '{"nodeid":"b","phase":"call","outcome":"failed","detail":"private"}\n'
    )
    progress = PytestProgress(tmp_path, Terminal(color=True))
    line = progress.read()
    assert "2 FAILED" in line and "Ошибки до вызова теста (setup) · 1 из 2" in line
    assert "private" not in line and progress.read() == line


def test_terminal_never_colors_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = Run("web", reports=tmp_path)
    run.terminal = Terminal(color=True)
    run.result("browser", "RUNNING")
    run.result("browser", "FAILED (1) browser.log")
    output = capsys.readouterr().out
    assert "\033[1;36mRUNNING\033[0m" in output
    assert "\033[1;31mFAILED\033[0m (1) browser.log" in output
    assert run.status["browser"] == "FAILED (1) browser.log"
    assert "\\u001b" not in (run.root / "summary.json").read_text()
