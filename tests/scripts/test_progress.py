"""Progress is advisory. Count a case once and never certify partial results."""

from pathlib import Path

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
    run.taskiq.observe("k6-local-wait", "flows_worker", TaskiqGroup(consumers=6, pending=12, lag=0))
    line = await run.progress_line(run.started + 5)
    assert "k6-local-wait" in line and "выдано без подтверждения 12 · в очереди 0" in line


def test_load_duration_is_not_a_task_success_rate(tmp_path: Path) -> None:
    path = tmp_path / "k6-smoke.log"
    _ = path.write_text("running (49.0s), 12/20 VUs, 9 complete and 0 interrupted iterations\na2a_async ↓ [ 100% ] 13/20 VUs 20s\n")
    assert StressProgress(path).read() == "время профиля 100% · активных VU 12/20"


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
    run.result("stack-wait", "RUNNING")
    run.observe_stack_owner(42)
    run.gate_names = {"gate-a", "gate-b"}
    run.result("gate-a", "RUNNING")
    run.result("gate-a", "OK")
    queued = await run.progress_line(run.started + 10)
    assert "ждём стенд" in queued and "PID 42" in queued and "1/2 (50%)" in queued
    run.result("stack-wait", "BLOCKED busy")
    blocked = await run.progress_line(run.started + 20)
    assert "pytest не запустится" in blocked and "WAIT_FOR_STACK=1" in blocked
    assert "ждём" not in blocked
