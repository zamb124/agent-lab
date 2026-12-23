"""Progress is advisory. Count a case once and never certify partial results."""

from pathlib import Path

from scripts.testing.evidence import Evidence
from scripts.testing.progress import BrowserProgress, PytestProgress, StackProgress, fraction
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
