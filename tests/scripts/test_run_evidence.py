"""Проверка полноты по исходным nodeid контроллера, без разбора имён JUnit."""

import asyncio
import socket
import sys
from pathlib import Path

import pytest

from core.types import parse_json_object
from scripts.testing.evidence import Evidence
from scripts.testing.inventory import pytest_counts, pytest_inventory
from scripts.testing.memory_guard import MemorySample
from tests.fixtures.clients import ServiceClients
from tests.scripts.pytest_probe import run_pytest_probe


def test_two_variants_require_two_results(tmp_path: Path) -> None:
    ids = ["ui/playwright.spec.py::test_a[x.y]", "ui/playwright.spec.py::test_a[x/y]"]
    evidence = Evidence(tmp_path)
    evidence.collect(ids)
    evidence.collect(ids)
    for phase in ("setup", "call", "teardown"):
        evidence.record(ids[0], phase, "passed")
    assert evidence.missing == ids[1:]
    assert not evidence.complete
    for phase in ("setup", "call", "teardown"):
        evidence.record(ids[1], phase, "passed")
    assert evidence.complete


@pytest.mark.parametrize("outcome", ["skipped", "failed", "rerun", "xpass"])
def test_first_failure_is_final(tmp_path: Path, outcome: str) -> None:
    evidence = Evidence(tmp_path)
    evidence.collect(["a"])
    evidence.record("a", "setup", "passed")
    evidence.record("a", "call", outcome)
    evidence.record("a", "call", "passed")
    evidence.record("a", "teardown", "passed")
    assert not evidence.complete
    assert evidence.failed == ["a"]


def test_failure_journal_survives_multiple_workers_and_phases(tmp_path: Path) -> None:
    probe = tmp_path / "test_errors.py"
    _ = probe.write_text(
        """import pytest
@pytest.fixture
def broken(): raise RuntimeError('setup failed')
def test_setup(broken): pass
def test_call(): assert False, 'call failed'
def test_skipped(): pytest.skip('missing fixture')
"""
    )
    _ = run_pytest_probe(probe, "tests.scheduling", workers=2, expected_exit=1)
    counts = pytest_counts(tmp_path / "report", None)
    assert counts is not None and not counts.verified
    assert (counts.collected, counts.passed, counts.failed, counts.skipped, counts.unfinished) == (3, 0, 2, 1, 0)
    assert "НЕ ПОДТВЕРЖДЕНО" in counts.describe()
    journal = tmp_path / "report/failures.jsonl"
    entries = [parse_json_object(line, "failure") for line in journal.read_text().splitlines()]
    assert len(entries) == 3
    assert all(str(entry["worker"]).startswith("gw") for entry in entries)
    assert {(entry["phase"], entry["outcome"]) for entry in entries} == {
        ("setup", "failed"), ("call", "failed"), ("call", "skipped"),
    }
    for entry in entries:
        name = str(entry["nodeid"]).split("::")[-1]
        expected = {"test_setup": "setup failed", "test_call": "call failed", "test_skipped": "missing fixture"}
        assert expected[name] in str(entry["detail"])


def test_missing_duplicate_stale_or_foreign_report_fails(tmp_path: Path) -> None:
    evidence = Evidence(tmp_path)
    assert not evidence.complete
    evidence.collect(["a", "a"])
    evidence.record("b", "call", "passed")
    assert not evidence.complete
    with pytest.raises(FileExistsError):
        _ = Evidence(tmp_path)
    with pytest.raises(ValueError, match="collection"):
        evidence.collect(["different"])


def test_replacement_worker_reports_changed_node_ids(tmp_path: Path) -> None:
    evidence = Evidence(tmp_path)
    evidence.collect(["a", "b"])
    with pytest.raises(ValueError, match="added=.*router"):
        evidence.collect(["a", "b", "router"])
    with pytest.raises(ValueError, match="order at 0"):
        evidence.collect(["b", "a"])
    assert evidence.ids == ("a", "b")


def test_inventory_detects_missing_kit_and_async_module(tmp_path: Path) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    for filename in ("test_example.py", "playwright.spec.py", "demo_pilot.py"):
        _ = (tests / filename).write_text("async def test_case(): pass\n")
    missing = pytest_inventory(tmp_path, ("tests",)).missing(["tests/demo_pilot.py::test_case"])
    assert missing == ["tests/playwright.spec.py::test_case", "tests/test_example.py::test_case"]


def test_browser_variants_are_independent(tmp_path: Path) -> None:
    import json

    from scripts.testing.inventory import expected_web, verify_web

    spec = "tests/frontend_core/touch/nested/editor.spec.ts"
    (tmp_path / spec).parent.mkdir(parents=True)
    (tmp_path / spec).touch()
    expected = expected_web(tmp_path, "touch")
    assert {("chromium", spec), ("webkit", spec)} <= expected
    receipt = tmp_path / "touch.json"
    sessions = [
        {
            "file": file,
            "browser": browser,
            "passed": True,
            "results": {"suites": [], "tests": [{"name": "tap", "passed": True}]},
        }
        for browser, file in sorted(expected)
    ]
    _ = receipt.write_text(json.dumps(sessions))
    assert verify_web(tmp_path, "touch", receipt) == len(sessions)
    for invalid in (
        sessions[:-1],
        sessions + sessions[:1],
        [row for row in sessions if row["browser"] == "chromium"],
    ):
        _ = receipt.write_text(json.dumps(invalid))
        with pytest.raises(ValueError, match="missing"):
            _ = verify_web(tmp_path, "touch", receipt)


def test_browser_evidence_requires_distinct_paths_and_clean_sessions(tmp_path: Path) -> None:
    import json

    from scripts.testing.inventory import verify_web

    file = "tests/frontend_core/browser/page.spec.ts"
    source = tmp_path / file
    source.parent.mkdir(parents=True)
    source.touch()
    receipt = tmp_path / "browser.json"

    def verify(second: str, *, errors: bool = False, passed: bool = True) -> int:
        results = {
            "tests": [],
            "suites": [
                {"name": title, "tests": [{
                    "name": "tap", "passed": title == "menu" or passed,
                    "error": None if title == "menu" or passed else {
                        "message": "Missing factory\nlarge dump", "stack": "  at render (apps/demo/page.ts:22:5)",
                    },
                }], "suites": []}
                for title in ("menu", second)
            ],
        }
        _ = receipt.write_text(json.dumps([{
            "file": file, "browser": "chromium", "passed": passed, "results": results,
            "errors": [{"message": "unhandled rejection"}] if errors else [],
        }]))
        return verify_web(tmp_path, "browser", receipt)

    assert verify("dialog") == 2
    with pytest.raises(ValueError, match="Duplicate test.*menu / tap"):
        _ = verify("menu")
    with pytest.raises(ValueError, match="failed sessions"):
        _ = verify("dialog", errors=True)
    with pytest.raises(ValueError, match=r"page.spec.ts .*FAILED dialog / tap · Missing factory \[apps/demo/page.ts:22:5\]"):
        _ = verify("dialog", passed=False)


def test_unit_evidence_rejects_a_duplicate_inside_one_file(tmp_path: Path) -> None:
    import json

    from scripts.testing.inventory import verify_web

    source = tmp_path / "tests/frontend_core/unit/example.spec.ts"
    source.parent.mkdir(parents=True)
    source.touch()
    receipt = tmp_path / "unit.json"
    case = {"fullName": "example one", "status": "passed"}
    _ = receipt.write_text(json.dumps({"testResults": [{"name": str(source), "assertionResults": [case, case]}]}))
    with pytest.raises(ValueError, match="Duplicate test.*example one"):
        _ = verify_web(tmp_path, "unit", receipt)


def test_native_slots_and_load_are_isolated() -> None:
    from scripts.testing.profiles import device_cases, stress_environment

    cases = [
        (case, case.environment(index))
        for platform in ("ios", "android")
        for index, case in enumerate(device_cases(platform))
    ]
    slots = [env for _, env in cases]
    names = {"resume", "files", "company", "retry", "notification", "support", "calendar", "delivery", "timer-replay"}
    expected = {(platform, name) for platform in ("ios", "android") for name in names}
    assert {(case.platform, case.name) for case, _ in cases} == expected
    assert len(slots) == len(expected)
    for case, env in cases:
        if case.name == "support":
            assert case.pytest_paths == ("tests/ui/e2e/native_support.py",)
            assert env["LINNEX_SIM_PUSH"] == {"ios": "apns", "android": "fcm"}[case.platform]
    for key in ("UI_E2E_WORKER", "LINNEX_SIM_PORT", "LINNEX_ANDROID_PORT"):
        assert len({env[key] for env in slots}) == len(cases)
    stress = stress_environment("hard", "reports")
    assert stress["URL"] == "http://127.0.0.1:9001"
    assert stress["TOKEN"] and stress["TOKEN"] == stress["STRESS_TOKEN"]
    assert stress["STRESS_COMPANY_ID"] == "system"
    with pytest.raises(ValueError):
        _ = stress_environment("prod", "reports")


def test_command_result_preserves_observable_differences() -> None:
    from tests.realtime.contracts import CommandResult

    normalize = CommandResult(frozenset({"updated_at"})).normalize
    ws = {"items": [{"title": "task-ws", "status": "open", "updated_at": 1}]}
    rest = {"items": [{"title": "task-rest", "status": "open", "updated_at": 2}]}
    assert normalize(ws) == normalize(rest)
    rest["items"][0]["status"] = "done"
    assert normalize(ws) != normalize(rest)
    assert normalize("item-restore") == "item-restore"


@pytest.mark.parametrize(("only", "speech"), [
    ("", True), ("voice", True), ("ui", True),
    ("tests/sync/live_employee_voice.py::test_two_employees_selective_speech_and_worktracker[short]", True),
    ("tests/ui/e2e/live_sync_employee.py", True),
    ("tests/sync/test_employee_call_actions.py", False), ("router", False),
    ("tests/inference", False),
    ("tests/inference/test_qwen_tts_engine.py::test_qwen_synthesize_speakers_case_and_instruct", False),
    ("tests/inference/test_gigaam_load_integration.py::test_gigaam_transcribes_tts_russian_speech", False),
    ("tests/inference/test_qwen_tts_engine.py::test_synthesize_unknown_speaker_raises", False),
    ("tests/inference/test_gigaam_load_integration.py::test_gigaam_load_unknown_repo_raises", False),
])
def test_speech_weights_are_lazy_and_voice_routing_matches_the_suite(
    only: str, speech: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from apps.inference.config import InferenceServiceSettings
    from apps.inference.worker_registry import resolved_enabled_workers
    from core.app.factory import load_service_settings
    from scripts.testing.run import Run
    from scripts.testing.stack import build_granian_services

    key = "INFERENCE__INFRA__ENABLED_WORKERS"
    monkeypatch.setenv(key, '["embedding"]')
    env = Run(only, reports=tmp_path).env
    assert key not in env
    service = next(s for s in build_granian_services(1) if s.name == "inference")
    for name, value in service.env.items():
        monkeypatch.setenv(name, value)
    settings, _ = load_service_settings("inference", InferenceServiceSettings)
    cfg = settings.inference.infra
    assert resolved_enabled_workers(cfg) == {"embedding", "rerank", "vad", "stt", "tts", "chat"}
    assert not (cfg.stt_models or cfg.tts_models or cfg.vad_models or cfg.chat_models)
    if speech:
        assert env["VOICE__STT__INFERENCE__ENABLED"] == env["VOICE__TTS__INFERENCE__ENABLED"] == "true"


@pytest.mark.parametrize("only", ["", "ui", "router", "crawl", "tests/core/files", "tests/ui/e2e/test_flows_node_assistant.py"])
def test_runs_do_not_inherit_external_llm_routes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, only: str,
) -> None:
    from scripts.testing.run import Run

    keys = {"TEST_LIVE_MODEL", "TEST_LIVE_SCOPE", "TEST_FILES_SCOPE", "TEST_LIVE_ROUTES", "TEST_LIVE_CATALOG",
            "FILES_LIVE_PROVIDER", "FILES_LIVE_MODEL", "LINNEX_DESKTOP_LIVE_PROVIDERS",
            "LLM__OPENAI__API_KEY", "LLM__OPENAI__BASE_URL", "llm__groq__api_keys"}
    for key in keys:
        monkeypatch.setenv(key, "inherited")
    assert keys.isdisjoint(Run(only, reports=tmp_path).env)


def test_worker_budget_includes_ui_paths_and_honours_explicit_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    from scripts.testing.run import Run

    monkeypatch.delenv("XDIST_WORKERS", raising=False)
    monkeypatch.setenv("WORKERS", "auto")
    monkeypatch.setattr("scripts.testing.run.sample_memory", lambda: MemorySample(65536, 32768, 1000, 1))
    monkeypatch.setattr("os.process_cpu_count", lambda: 14)
    monkeypatch.setattr("os.sysconf", {"SC_PHYS_PAGES": 1 << 24, "SC_PAGE_SIZE": 4096}.__getitem__)
    assert Run("tests/scripts", reports=tmp_path).workers == 7
    assert Run("tests/ui/e2e", reports=tmp_path).workers == 4
    assert Run("ui", reports=tmp_path).workers == 4
    for only in ("", "tests/ui/e2e tests/scripts"):
        mixed = Run(only, reports=tmp_path)
        assert (mixed.workers, mixed.build_workers) == (7, 4)
        assert mixed.env["WORKERS"] == "7"
        assert mixed.env["CARGO_BUILD_JOBS"] == "2"
    monkeypatch.setattr("os.sysconf", {"SC_PHYS_PAGES": 3 << 20, "SC_PAGE_SIZE": 4096}.__getitem__)
    limited = Run("", reports=tmp_path)
    assert (limited.workers, limited.build_workers) == (3, 3)
    monkeypatch.setenv("WORKERS", "6")
    assert Run("tests/ui/e2e", reports=tmp_path).workers == 6
    explicit = Run("", reports=tmp_path)
    assert (explicit.workers, explicit.build_workers) == (6, 6)
    monkeypatch.setenv("WORKERS", "0")
    with pytest.raises(ValueError, match="WORKERS"):
        _ = Run("ui", reports=tmp_path)


def test_flows_concurrency_limit_is_local_to_functional_stack(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing import stack

    monkeypatch.delenv("TEST_STACK_PROFILE", raising=False)
    services = stack.build_taskiq_worker_services(5)
    flows = next(service for service in services if service.stream_name == "flows_worker")
    assert flows.env["TASKS__STREAM_READ_COUNT"] == "1"
    assert stack._taskiq_command(flows)[-2:] == ["--max-async-tasks", "4"]
    for service in services:
        if service != flows:
            assert "TASKS__STREAM_READ_COUNT" not in service.env
            assert "--max-async-tasks" not in stack._taskiq_command(service)
    monkeypatch.setenv("TEST_STACK_PROFILE", "stress")
    stress = stack.build_taskiq_worker_services(5)
    assert all("TASKS__STREAM_READ_COUNT" not in service.env for service in stress)
    assert "--max-async-tasks" not in stack._taskiq_command(flows)


def test_stack_capacity_follows_workers() -> None:
    from scripts.testing.stack import scale_stack_workers

    assert [scale_stack_workers(6, n) for n in (1, 3, 5, 10, 15)] == [2, 2, 3, 6, 9]
    with pytest.raises(ValueError):
        _ = scale_stack_workers(6, 0)


@pytest.mark.parametrize(
    ("only", "status", "elapsed", "complete", "fast"),
    [
        ("web", "OK", 5, False, False),
        ("", "FAILED", 5, False, False),
        ("", "OK", 301, True, False),
        ("", "OK", 300, True, True),
    ],
)
def test_time_goal_requires_success_of_all_suites(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    only: str,
    status: str,
    elapsed: int,
    complete: bool,
    fast: bool,
) -> None:
    from scripts.testing.run import Run

    run = Run(only, reports=tmp_path)
    monkeypatch.setattr("scripts.testing.run.monotonic", lambda: run.started + elapsed)
    run.status.update(dict.fromkeys(run.required, "OK"))
    run.ready_at = run.started
    run.result("browser", status)
    assert run.finish() == int(status != "OK")
    report = parse_json_object((run.root / "summary.json").read_text())
    assert report["full_passed"] is complete
    assert report["within_300s_functional"] is fast


@pytest.mark.timeout(10)
async def test_step_kills_child_and_reports_timeout(tmp_path: Path) -> None:
    from time import monotonic

    from scripts.testing.run import Run

    started = monotonic()
    run = Run("tests/scripts/test_run_evidence.py", reports=tmp_path)
    assert not await run.step(
        "timeout", sys.executable, "-c", "import time; time.sleep(30)", timeout=0.8
    )
    assert run.status["timeout"] == "INTERRUPTED timeout=0.8s timeout.log"
    assert monotonic() - started < 5.0


async def test_repeated_cancellation_waits_for_stack_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.testing import run
    from scripts.testing.resources import run_resources

    # A real child owns the inherited descriptor until the test releases it.
    # Never point the nested cleanup at the outer suite's stack.
    probe = tmp_path / "shutdown.py"
    _ = probe.write_text(
        "import pathlib, sys, time\n"
        "root = pathlib.Path(__file__).parent\n"
        "assert sys.argv[1] == 'down'\n"
        "(root / 'ready').touch()\n"
        "while not (root / 'release').exists(): time.sleep(0.01)\n"
        "(root / 'closed').touch()\n"
    )
    monkeypatch.setattr(run, "_STACK", (sys.executable, str(probe)))
    job = run.Run("tests/scripts", reports=tmp_path)
    with run_resources() as resources, probe.open() as lease:
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            owner = tasks.create_task(job._join_cleanup(lease.fileno(), resources, frozenset()))
            try:
                while not (tmp_path / "ready").exists():
                    await asyncio.sleep(0.01)
                for _ in range(2):
                    assert owner.cancel()
                    await asyncio.sleep(0)
                    assert not owner.done()
            finally:
                (tmp_path / "release").touch()
        assert owner.cancelled()
        assert resources.owner.done()
    assert (tmp_path / "closed").exists()
    assert job.status["cleanup"] == job.status["resources"] == "OK"


async def test_only_immutable_program_ids_cross_workers(tmp_path: Path) -> None:

    from core.capabilities import CodeValidationResponse
    from tests.sandbox.tool_vm import ProgramKey, Publications

    calls = 0

    async def publish() -> CodeValidationResponse:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        return CodeValidationResponse(valid=True, program_id=f"{calls:064x}")

    workers = [Publications(tmp_path) for _ in range(2)]
    key = ProgramKey("company", "python", "source")
    left, right = await asyncio.gather(*(worker.resolve(key, publish) for worker in workers))
    assert left.program_id == right.program_id and calls == 1
    variants: list[ProgramKey] = [
        key._replace(company_id="other"),
        key._replace(language="go"),
        key._replace(source="changed"),
    ]
    for variant in variants:
        other = await workers[0].resolve(variant, publish)
        assert other.program_id != left.program_id
    assert calls == 4
    assert {path.read_text() for path in tmp_path.glob("*/*.id")} == {
        f"{number:064x}" for number in range(1, 5)
    }
    assert len(list(tmp_path.glob("*/*.startup.json"))) == 4
    assert not list(tmp_path.rglob("*.lock"))

    async def fail() -> CodeValidationResponse:
        raise RuntimeError("compiler unavailable")

    broken = key._replace(source="broken")
    with pytest.raises(RuntimeError, match="compiler unavailable"):
        _ = await workers[0].resolve(broken, fail)
    with pytest.raises(RuntimeError, match="did not complete"):
        _ = await workers[1].resolve(broken, publish)
    assert calls == 4


def test_profiles_resolve_unique_existing_sources() -> None:
    from scripts.testing.file_acceptance import ROOT
    from scripts.testing.profiles import selection

    assert selection("") == ("tests",)
    for name in ("agent-access", "ui", "kit", "sandbox", "kata", "voice", "crawl"):
        paths = selection(name)
        assert paths and len(paths) == len(set(paths))
        for node in paths:
            path = ROOT / node.partition("::")[0]
            assert path.exists(), node
            assert not any(ROOT / other in path.parents for other in paths), node
    for name in ("web", "rust", "desktop-rust", "static", "k6"):
        assert not selection(name)
    for invalid in ("missing", "tests/../Makefile", "tests/../tests", "--collect-only"):
        with pytest.raises(ValueError):
            _ = selection(invalid)


def test_browser_early_failure_names_the_source(tmp_path: Path) -> None:
    from scripts.testing.inventory import verify_web

    receipt = tmp_path / "browser.json"
    _ = receipt.write_text('[{"browser":"chromium","file":"a.spec.ts","passed":false}]')
    with pytest.raises(ValueError, match="chromium/a.spec.ts"):
        _ = verify_web(tmp_path, "browser", receipt)


async def test_pool_does_not_share_client_state(service_clients: ServiceClients) -> None:
    async with service_clients.open("realtime", {"X-Test": "first"}) as first:
        first.cookies.set("identity", "first")
        assert (await first.get("/health")).status_code == 200
    async with service_clients.open("realtime") as second:
        assert "X-Test" not in second.headers and "identity" not in second.cookies
        assert (await second.get("/health")).status_code == 200


def test_interrupted_workers_report_progress_without_certifying_a_run(tmp_path: Path) -> None:
    from scripts.testing.inventory import verify_pytest

    evidence = Evidence(tmp_path)
    evidence.collect(["done", "active", "unseen"])
    timing = tmp_path / "platform_test_timing_1"
    timing.mkdir()
    _ = (timing / "gw0.jsonl").write_text(
        '{"kind":"phase","nodeid":"done","phase":"teardown"}\n' * 2
        + '{"kind":"fixture","nodeid":"unseen"}\n'
    )
    _ = (timing / "gw1.jsonl").write_text(
        '{"kind":"phase","nodeid":"active","phase":"call"}\n'
        + '{"kind":"phase","nodeid":"other","phase":"teardown"}\n{"kind":'
    )
    inventory = pytest_inventory(tmp_path, ())
    with pytest.raises(ValueError, match="collected=3 teardown=1 unfinished=1 unseen=1 unexpected=1 malformed=1"):
        _ = verify_pytest(tmp_path, tmp_path, inventory)
    counts = pytest_counts(tmp_path, None)
    assert counts is not None and not counts.verified
    assert counts.passed is None and counts.unfinished == 2
    assert not (tmp_path / "results.json").exists()


@pytest.mark.parametrize("controller_started", [False, True])
def test_interruption_before_collection_has_no_receipt(tmp_path: Path, controller_started: bool) -> None:
    from scripts.testing.inventory import verify_pytest
    from scripts.testing.progress import PytestProgress

    if controller_started:
        _ = Evidence(tmp_path)
    assert PytestProgress(tmp_path).read() == "сбор тестов"
    with pytest.raises(ValueError, match="не завершил сбор тестов"):
        _ = verify_pytest(tmp_path, tmp_path, pytest_inventory(tmp_path, ()))


async def test_cancelled_suite_reports_missing_results(tmp_path: Path) -> None:
    from scripts.testing.run import Run

    run = Run("", reports=tmp_path)
    case = "tests/ui/e2e/native_resume.py::test_resume"
    Evidence(run.root).collect([case])
    reader, writer = socket.socketpair()
    with reader, writer:
        reader.setblocking(False)
        fd = writer.fileno()
        async with asyncio.TaskGroup() as jobs:
            suite = jobs.create_task(run.pytest_suite(
                "android-resume", run.root, (case,), sys.executable, "-c",
                f"import os, signal; os.write({fd}, b'1'); signal.pause()", fd=fd,
            ))
            async with asyncio.timeout(10):
                assert await asyncio.get_running_loop().sock_recv(reader, 1) == b"1"
            assert suite.cancel()
    assert suite.cancelled()
    assert run.status["android-resume"].startswith("INTERRUPTED")
    assert "collected=1 teardown=0 unfinished=0 unseen=1" in run.status["android-resume-evidence"]
    assert not (run.root / "results.json").exists()


def test_interrupted_heartbeat_identifies_workers_before_phase_reports(tmp_path: Path) -> None:
    import os
    import time

    from scripts.testing.inventory import verify_pytest
    from scripts.testing.paths import write_json
    from scripts.testing.progress import PytestProgress

    Evidence(tmp_path).collect(["loading", "running", "done", "unseen"])
    timing = tmp_path / "platform_test_timing_1"
    timing.mkdir()
    for worker, phase, node in (
        ("gw0", "setup", "loading"), ("gw1", "call", "running"),
        ("gw2", "teardown", "done"), ("gw3", "idle", "unseen"),
    ):
        write_json(timing / f"{worker}.heartbeat.json", {
            "worker": worker, "pid": os.getpid(), "phase": phase, "nodeid": node,
            "fixture_name": "sdk_manifest" if worker == "gw0" else "", "scope": "",
            "phase_started_wall": time.time() - (20 if worker == "gw0" else 15),
        })
    _ = (timing / "gw2.jsonl").write_text('{"kind":"phase","nodeid":"done","phase":"teardown"}\n')
    _ = (timing / "gw4.heartbeat.json").write_text('{"worker":')
    progress = PytestProgress(tmp_path)
    assert "1/4 (25%) · gw0:setup/sdk_manifest " in progress.read()
    with pytest.raises(ValueError, match="teardown=1 unfinished=2 unseen=1 unexpected=0 malformed=1") as error:
        _ = verify_pytest(tmp_path, tmp_path, pytest_inventory(tmp_path, ()))
    assert "gw0:setup/sdk_manifest" in str(error.value) and "gw1:call" in str(error.value)
    assert "gw2" not in str(error.value) and "gw3" not in str(error.value)
    (timing / "gw0.heartbeat.json").unlink()
    assert "1/4 (25%) · gw1:call " in progress.read()
    assert not (tmp_path / "results.json").exists()


def test_junit_and_native_phases_must_agree(tmp_path: Path) -> None:
    import json

    from scripts.testing.evidence import NODE_PROPERTY, SUBTEST_PROPERTY, SUCCESS
    from scripts.testing.inventory import capture_pytest_inventory, verify_pytest

    module = tmp_path / "test_ok.py"
    _ = module.write_text("def test_ok(): pass\n")
    node = f"{module.name}::test_ok"
    directory = tmp_path / "report"
    directory.mkdir()
    inventory = capture_pytest_inventory(tmp_path, directory, (module.name,))
    with pytest.raises(FileExistsError):
        _ = capture_pytest_inventory(tmp_path, directory, (module.name,))
    _ = (directory / "collected.json").write_text(json.dumps([node]))
    receipt = directory / "results.json"
    data = dict(
        collected=1,
        executed=1,
        complete=True,
        duplicates=0,
        missing=[],
        unexpected=[],
        failed=[],
        lost_workers=[],
        phases={node: SUCCESS},
        subtests={},
    )
    _ = receipt.write_text(json.dumps(data))
    junit = directory / "junit.xml"
    prop = f'<property name="{NODE_PROPERTY}" value="{node}"/>'
    case = f"<testcase><properties>{prop}</properties></testcase>"
    for content in (
        "",
        "<testcase/>",
        case * 2,
        case.replace(node, "other"),
        case.replace(prop, prop * 2),
        case.replace("</testcase>", "<skipped/></testcase>"),
    ):
        _ = junit.write_text(f"<testsuite>{content}</testsuite>")
        with pytest.raises(ValueError, match="JUnit"):
            _ = verify_pytest(tmp_path, directory, inventory)
    _ = junit.write_text(f"<testsuite>{case}</testsuite>")
    assert verify_pytest(tmp_path, directory, inventory).complete
    _ = receipt.write_text(json.dumps({**data, "lost_workers": ["gw0"]}))
    with pytest.raises(ValueError, match="Lost pytest workers"):
        _ = verify_pytest(tmp_path, directory, inventory)
    outcomes = ["passed", "passed"]
    _ = receipt.write_text(json.dumps({**data, "subtests": {node: outcomes}}))
    with pytest.raises(ValueError, match="JUnit subtest count"):
        _ = verify_pytest(tmp_path, directory, inventory)
    count = f'<property name="{SUBTEST_PROPERTY}" value="2"/>'
    _ = junit.write_text(f"<testsuite>{case.replace(prop, prop + count)}</testsuite>")
    checked = verify_pytest(tmp_path, directory, inventory)
    assert checked.subtests == {node: outcomes}
    counts = pytest_counts(directory, checked)
    assert counts is not None and counts.verified
    assert counts.collected == counts.passed == 1 and counts.subtests == 2
    assert "прошли 1/1 (100%)" in counts.describe() and "сверено с JUnit" in counts.describe()
    for invalid in (
        {"phases": {node: SUCCESS[:-1]}},
        {"phases": {node: [*SUCCESS, *SUCCESS]}},
        {"subtests": {"unknown": outcomes}},
        {"subtests": {node: list[str]()}},
        *({"subtests": {node: ["passed", status]}} for status in ("skipped", "failed", "xfail")),
    ):
        _ = receipt.write_text(json.dumps({**data, **invalid}))
        with pytest.raises(ValueError, match="Incomplete pytest"):
            _ = verify_pytest(tmp_path, directory, inventory)


def test_node_inventory_requires_each_script_and_no_skips(tmp_path: Path) -> None:
    from scripts.testing.inventory import node_sources, verify_node

    folder = tmp_path / "tests/scripts/nested"
    folder.mkdir(parents=True)
    for name in ("one.test.ts", "two.test.mjs", "helper.ts"):
        (folder / name).touch()
    sources = node_sources(tmp_path)
    assert sources == ["tests/scripts/nested/one.test.ts", "tests/scripts/nested/two.test.mjs"]
    receipt = tmp_path / "node.xml"
    first = f'<testcase file="{tmp_path / sources[0]}"/>'
    second = f'<testcase file="{sources[1]}"/>'
    _ = receipt.write_text(f"<testsuites>{first}{second}</testsuites>")
    assert verify_node(tmp_path, receipt, sources) == 2
    for invalid in (first, first * 2, first + second + "<skipped/>"):
        _ = receipt.write_text(f"<testsuites>{invalid}</testsuites>")
        with pytest.raises(ValueError):
            _ = verify_node(tmp_path, receipt, sources)


@pytest.mark.parametrize(
    "missing",
    [
        "browser-evidence", "android-calendar", "k6-hard", "sandbox-rust",
        "router-rust", "lint-router", "native-rust-evidence", "lint-native", "resources", "desktop-updater",
        "sandbox-rust-evidence", "router-rust-list", "desktop-rust-evidence", "desktop-doc-evidence",
    ],
)
def test_full_run_cannot_greenlight_an_absent_suite(tmp_path: Path, missing: str) -> None:
    from scripts.testing.run import Run

    run = Run("", reports=tmp_path)
    run.status.update(dict.fromkeys(run.required, "OK"))
    del run.status[missing]
    assert run.finish() == 1
    report = parse_json_object((run.root / "summary.json").read_text())
    assert report["missing_steps"] == [missing]
    steps = report["steps"]
    assert isinstance(steps, dict) and steps["overall"] == "FAILED"
    assert not report["within_300s_functional"]
    assert not report["full_passed"]


def test_mixed_selection_keeps_cases_and_rejects_overlapping_paths() -> None:
    from scripts.testing.profiles import intersects, selection

    module = "tests/scripts/test_run_evidence.py"
    case = f"{module}::test_example[with spaces]"
    desktop = "tests/ui/desktop/test_native_window.py"
    paths = selection(f"{case} {desktop}")
    assert paths == (case, desktop)
    assert intersects(paths, "tests/ui/desktop")
    assert not intersects(paths, "tests/ui/desktop/test_native_updater.py")
    assert intersects(selection(""), "tests/sdk")
    assert selection("router") == ("tests/router",)
    for scope in (f"{case} {module}", f"{module} {case}", f"tests/scripts/ {module}", f"{case} {case}"):
        with pytest.raises(ValueError, match="Повторная выборка"):
            _ = selection(scope)


def test_inventory_finds_unregistered_modules_and_separates_device_cases(tmp_path: Path) -> None:
    folder = tmp_path / "tests/ui/e2e"
    folder.mkdir(parents=True)
    native = folder / "native_calendar.py"
    _ = native.write_text("async def test_calendar_on_device(): pass\n")
    _ = (folder / "helper.py").write_text(
        '"""\ndef test_example(): pass\n"""\n'
        + "@pytest.fixture(scope='session')\ndef test_account(): pass\n"
    )
    _ = (folder / "misspelled.py").write_text("class TestCheckout:\n    async def test_submit(self): pass\n")
    assert pytest_inventory(tmp_path, ("tests/ui/e2e",)).missing([]) == [
        "tests/ui/e2e/misspelled.py::TestCheckout::test_submit"
    ]
    assert pytest_inventory(tmp_path, ("tests/ui/e2e/native_calendar.py",)).missing([]) == [
        "tests/ui/e2e/native_calendar.py::test_calendar_on_device"
    ]


def test_inventory_checks_members_and_exact_parameters_in_partial_modules(tmp_path: Path) -> None:
    module = "test_shop.py"
    _ = (tmp_path / module).write_text(
        """class TestOrders:
    def test_create(self): pass
    async def test_cancel(self): pass
def test_other(): pass
"""
    )
    orders = f"{module}::TestOrders"
    create = f"{orders}::test_create"
    cancel = f"{orders}::test_cancel"
    selected = f"{create}[store::one/a]"
    ids = [selected]
    assert pytest_inventory(tmp_path, (module,)).missing(ids) == [cancel, f"{module}::test_other"]
    assert pytest_inventory(tmp_path, (orders,)).missing(ids) == [cancel]
    assert pytest_inventory(tmp_path, (create,)).missing(ids) == []
    assert pytest_inventory(tmp_path, (selected,)).missing(ids) == []
    other = f"{create}[store::two/b]"
    assert pytest_inventory(tmp_path, (selected, other)).missing(ids) == [other]


@pytest.mark.parametrize("change", ["add", "edit", "delete"])
def test_inventory_separates_source_changes_from_missing_cases(tmp_path: Path, change: str) -> None:
    folder = tmp_path / "tests"
    folder.mkdir()
    paths = ("tests",)
    module = folder / "test_sample.py"
    _ = module.write_text("def test_order(): pass\n")
    inventory = pytest_inventory(tmp_path, paths)
    inventory.require_unchanged(tmp_path)
    if change == "delete":
        module.unlink()
    else:
        target = module if change == "edit" else folder / "test_second.py"
        _ = target.write_text("def test_new_order(): pass\n")
    assert inventory.missing(["tests/test_sample.py::test_order"]) == []
    with pytest.raises(ValueError, match="sources changed during run.*tests/test_"):
        inventory.require_unchanged(tmp_path)


def test_inventory_rejects_shadowed_test_definitions(tmp_path: Path) -> None:
    module = "test_dup.py"
    _ = (tmp_path / module).write_text("def test_order(): pass\nasync def test_order(): pass\n")
    with pytest.raises(ValueError, match="Shadowed pytest case: test_dup.py::test_order"):
        _ = pytest_inventory(tmp_path, (module,))


def test_rust_evidence_binds_cases_to_the_executable(tmp_path: Path) -> None:
    from scripts.testing.inventory import verify_rust

    listing, log = tmp_path / "list", tmp_path / "run"
    left = "     Running unittests src/main.rs (target/a)"
    right = "     Running unittests src/main.rs (target/b)"
    end = "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s"
    _ = listing.write_text(
        f"{left}\nx: test\n1 test, 0 benchmarks\n{right}\ny: test\n1 test, 0 benchmarks\n"
    )
    valid = f"{left}\nrunning 1 test\ntest x ... ok\n{end}\n{right}\nrunning 1 test\ntest y ... ok\n{end}\n"
    _ = log.write_text(valid)
    assert verify_rust(listing, log) == 2
    for incomplete in (
        "", valid.split(right)[0], valid + valid, valid[:valid.rfind(end)],
        valid.replace("test y ... ok", "test x ... ok"),
        valid.replace("test x ... ok", "test x ... ignored"),
        valid.replace("test x ... ok", "test x ... ok\ntest x ... ok"),
        valid.replace("0 filtered out", "1 filtered out"),
        valid.replace("1 passed", "0 passed"),
    ):
        _ = log.write_text(incomplete)
        with pytest.raises(ValueError):
            _ = verify_rust(listing, log)


def test_empty_doc_target_requires_evidence_but_no_invented_test(tmp_path: Path) -> None:
    from scripts.testing.inventory import verify_rust

    listing, log = tmp_path / "list", tmp_path / "run"
    _ = listing.write_text("   Doc-tests empty\n0 tests, 0 benchmarks\n")
    _ = log.write_text(
        """   Doc-tests empty
running 0 tests
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
"""
    )
    with pytest.raises(ValueError):
        _ = verify_rust(listing, log)
    assert verify_rust(listing, log, docs_only=True) == 0
    _ = log.write_text("")
    with pytest.raises(ValueError):
        _ = verify_rust(listing, log, docs_only=True)

@pytest.mark.parametrize(("seconds", "fast"), [(300, True), (300.001, False), (301, False)])
def test_execution_budget_starts_at_readiness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seconds: float, fast: bool,
) -> None:
    from scripts.testing.run import Run

    run = Run("", reports=tmp_path)
    now = run.started + 45
    monkeypatch.setattr("scripts.testing.run.monotonic", lambda: now)
    run.result("stack", "OK")
    run.status.update(dict.fromkeys(run.functional, "OK"))
    now += seconds
    run.result("ios-calendar-evidence", "OK")
    now += 440
    run.result("k6-hard", "OK")
    run.result("cleanup", "RUNNING")
    now += 10
    run.result("cleanup", "OK")
    run.status.update(dict.fromkeys(run.required, "OK"))
    assert run.finish() == 0
    report = parse_json_object((run.root / "summary.json").read_text())
    assert report["functional_seconds"] == seconds
    assert report["after_stack_seconds"] == round(seconds + 440, 3)
    assert report["within_300s_functional"] is fast
    assert report["full_passed"] is True
    run.result("k6-hard", "FAILED")
    assert run.finish() == 1
    failed = parse_json_object((run.root / "summary.json").read_text())
    assert failed["functional_passed"] is True and failed["within_300s_functional"] is fast
    assert failed["full_passed"] is False


def test_one_upstream_failure_per_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing import corpus

    requests = 0

    def fetch() -> dict[str, int]:
        nonlocal requests
        requests += 1
        if requests == 1:
            raise TimeoutError("upstream")
        return {"file": 123}

    monkeypatch.setattr(corpus, "fetch_example_tree", fetch)
    monkeypatch.setenv(corpus.CORPUS_SNAPSHOT, str(tmp_path / "run1.json"))
    with pytest.raises(TimeoutError):
        _ = corpus.example_tree()
    with pytest.raises(RuntimeError, match="TimeoutError"):
        _ = corpus.example_tree()
    assert requests == 1
    monkeypatch.setenv(corpus.CORPUS_SNAPSHOT, str(tmp_path / "run2.json"))
    assert corpus.example_tree() == corpus.example_tree() == {"file": 123}
    assert requests == 2


@pytest.mark.parametrize(("cpus", "gib", "slots"), [(4, 16, 1), (14, 48, 1), (14, 64, 2), (16, 96, 3)])
def test_native_capacity_keeps_room_for_stack(cpus: int, gib: int, slots: int) -> None:
    from scripts.testing.profiles import native_capacity

    assert native_capacity(cpus=cpus, memory=gib << 30) == slots


async def test_failed_fcm_records_blocked_evidence_and_elapsed_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.testing.run import Run

    run = Run("", reports=tmp_path)

    async def unavailable(name: str, *_args: object, **_kwargs: object) -> bool:
        assert name == "android-fcm"
        run.result(name, "FAILED")
        return False

    monkeypatch.setattr(run, "step", unavailable)
    run.status.update({step: "OK" for step in run.functional if not step.startswith(
        ("android-notification", "android-calendar", "android-delivery", "android-fcm")
    )})
    run.result("stack", "OK")
    run.stack_ready.set()
    await run.release_devices(None)
    await run.devices("android", 0, push=True)
    assert run.status["android-notification-evidence"] == run.status["android-calendar-evidence"] == "BLOCKED android-fcm"
    assert run.status["android-delivery"] == "BLOCKED android-fcm"
    assert "android-delivery-evidence" not in run.status
    report = parse_json_object((run.root / "summary.json").read_text())
    assert report["functional_seconds"] is not None
    assert report["functional_passed"] is False
    assert report["within_300s_functional"] is False


def test_functional_budget_records_owners_and_waiters_without_ending_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.testing.run import FUNCTIONAL_BUDGET_SECONDS, Run

    run = Run("", reports=tmp_path)
    now = run.started + 70
    monkeypatch.setattr("scripts.testing.run.monotonic", lambda: now)
    run.result("stack", "OK")
    run.result("pytest", "RUNNING")
    run.native_owners.add("desktop-build")
    run.native_waiting["ios-resume"] = now + 20
    now += FUNCTIONAL_BUDGET_SECONDS
    run.report_functional_overrun()
    run.native_owners.clear()
    run.native_waiting.clear()
    now += 40
    run.result("pytest", "OK")
    report = parse_json_object((run.root / "summary.json").read_text())
    snapshot = report["functional_overrun"]
    assert isinstance(snapshot, dict)
    assert snapshot["after_stack_seconds"] == 300
    assert snapshot["running_seconds"] == {"pytest": 300}
    assert snapshot["owners"] == ["desktop-build"] and snapshot["waiting"] == {"ios-resume": 280}
    not_started = snapshot["not_started"]
    assert isinstance(not_started, list)
    assert "ios-resume" in not_started and "k6-hard" not in not_started
    assert report["functional_seconds"] is None and report["full_passed"] is False


async def test_native_waiter_cancellation_keeps_actual_owner(tmp_path: Path) -> None:
    from scripts.testing.run import Run

    run = Run("", reports=tmp_path)
    run.native_slots = asyncio.Semaphore(1)
    queued = asyncio.Event()

    async def wait() -> None:
        queued.set()
        async with run.native_slot("ios-files"):
            pytest.fail("A second device acquired an occupied slot")

    async with run.native_slot("android-resume"):
        waiter = asyncio.create_task(wait())
        _ = await queued.wait()
        _ = waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
    async with run.native_slot("desktop-build"):
        assert not run.native_waiting
    trace = [parse_json_object(line) for line in (run.root / "native-slots.jsonl").read_text().splitlines()]
    assert trace[1]["owners"] == trace[2]["owners"] == ["android-resume"]
    waiting = trace[1]["waiting"]
    assert isinstance(waiting, dict) and list(waiting) == ["ios-files"]
    assert trace[2]["waiting"] == {}
    assert trace[-1]["owners"] == []


@pytest.mark.parametrize("collected", [True, False])
async def test_device_boot_waits_for_dispatch_or_early_controller_exit(tmp_path: Path, collected: bool) -> None:
    from scripts.testing.resources import RESOURCE_DIR, startup
    from scripts.testing.run import Run

    run = Run("", reports=tmp_path)
    run.env[RESOURCE_DIR] = str(tmp_path)
    run.result("stack", "OK")
    run.stack_ready.set()
    exited = asyncio.Event()

    async def controller() -> None:
        _ = await exited.wait()

    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        python = group.create_task(controller())
        _ = group.create_task(run.release_devices(python))
        await asyncio.sleep(0)
        assert not run.devices_ready.is_set()
        if collected:
            with startup(tmp_path, "pytest-dispatch"):
                assert not run.devices_ready.is_set()
        else:
            exited.set()
        _ = await run.devices_ready.wait()
        assert python.done() is not collected
        exited.set()


async def test_device_lanes_and_stress_profiles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing.profiles import STRESS_PROFILES, device_cases
    from scripts.testing.run import Run

    monkeypatch.setenv("K6_NO_THRESHOLDS", "true")
    monkeypatch.setenv("PUSH_PROFILE", "production")
    monkeypatch.setenv("PUSH_TEST_FCM_FILE", "external")
    run = Run("", reports=tmp_path)
    assert "K6_NO_THRESHOLDS" not in run.env
    assert run.env["PUSH_PROFILE"] == "test"
    assert "PUSH_TEST_FCM_FILE" not in run.env
    calls: dict[str, dict[str, str]] = {}

    run.native_slots = asyncio.Semaphore(1)
    active = 0
    android_started = asyncio.Event()
    driver_ready = asyncio.Event()
    checking_sender = asyncio.Event()

    async def record(name: str, *_args: object, extra: dict[str, str] | None = None, **_kwargs: object) -> bool:
        nonlocal active
        if name == "mobile-prepare":
            assert not calls
            return True
        if name == "ios-driver":
            async with asyncio.timeout(5):
                _ = await android_started.wait()
            assert not driver_ready.is_set()
            driver_ready.set()
            return True
        assert extra is not None
        if name == "android-fcm":
            checking_sender.set()
        else:
            assert run.stack_ready.is_set()
        if name.startswith("android-") and name != "android-fcm":
            android_started.set()
        if name.startswith("ios-") and extra.get("LINNEX_SIM_FILES"):
            assert driver_ready.is_set()
        assert name not in calls
        calls[name] = extra
        if name != "android-fcm":
            active += 1
            assert active == 1
            await asyncio.sleep(0)
            active -= 1
        return True

    monkeypatch.setattr(run, "step", record)
    monkeypatch.setattr(run, "pytest_suite", record)
    async with asyncio.timeout(10), asyncio.TaskGroup() as jobs:
        _ = jobs.create_task(run.mobile(0))
        _ = await checking_sender.wait()
        assert list(calls) == ["android-fcm"]
        run.result("stack", "OK")
        run.stack_ready.set()
        await run.release_devices(None)
    assert driver_ready.is_set()
    for index, case in enumerate(device_cases("ios")):
        actual = calls.pop(f"ios-{case.name}")
        assert case.environment(index).items() <= actual.items()
    cases = list(device_cases("android"))
    assert calls.pop("android-fcm")["PUSH_CHECK_OAUTH"] == "1"
    assert len(calls) == len(cases)
    for index, case in enumerate(cases):
        actual = calls[f"android-{case.name}"]
        assert case.environment(index).items() <= actual.items()
        assert ("LINNEX_SIM_FCM_CHECKED" in actual) == case.push
    calls.clear()
    queues: list[str] = []

    async def wait_for_queue(stream: str) -> None:
        queues.append(stream)

    monkeypatch.setattr("scripts.testing.stack.wait_for_taskiq_idle", wait_for_queue)
    await run.stress()
    assert queues == ["flows_worker"] * len(STRESS_PROFILES)
    for profile in STRESS_PROFILES:
        assert run.status[f"k6-{profile}-wait"] == "OK"
        assert run.status[f"k6-{profile}-evidence"].startswith("FAILED")
    assert list(calls) == ["k6-build", *(f"k6-{profile}" for profile in STRESS_PROFILES)]
    assert {env["STRESS_BUNDLE"] for env in calls.values()} == {str(run.root / "flows.js")}


@pytest.mark.parametrize(("started", "completed", "iterations", "dropped"), [
    (0, 0, 0, 0), (5, 4, 4, 0), (5, 4, 5, 0), (5, 5, 5, 1), (5, 5, 5, 0),
])
def test_stress_requires_every_terminal_result(
    tmp_path: Path, started: int, completed: int, iterations: int, dropped: int,
) -> None:
    import json

    from scripts.testing.inventory import verify_stress

    counts = {
        "stress_a2a_started": started, "stress_a2a_completed": completed,
        "stress_started__flow__a": started, "stress_completed__flow__a": completed,
        "iterations": iterations, "dropped_iterations": dropped,
    }
    summary = tmp_path / "summary.json"
    metrics = {key: {"values": {"count": n}} for key, n in counts.items() if n}
    _ = summary.write_text(json.dumps({"stress_cases": ["flow__a"], "metrics": metrics}))
    if started == completed == iterations == 5 and not dropped:
        assert verify_stress(summary) == started
    else:
        with pytest.raises(ValueError, match="k6"):
            _ = verify_stress(summary)


def test_stress_cannot_replace_a_missing_branch_with_another_completion(tmp_path: Path) -> None:
    import json

    from scripts.testing.inventory import verify_stress

    counts = {
        "stress_a2a_started": 2, "stress_a2a_completed": 2, "iterations": 2,
        "stress_started__flow__a": 1, "stress_started__flow__b": 1,
        "stress_completed__flow__a": 2,
    }
    summary = tmp_path / "summary.json"
    metrics = {key: {"values": {"count": n}} for key, n in counts.items()}
    payload = {"stress_cases": ["flow__a", "flow__b"], "metrics": metrics}
    _ = summary.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="flow__a=2/1 flow__b=0/1"):
        _ = verify_stress(summary)

    # Both counters can be absent when a case was never scheduled.
    del metrics["stress_started__flow__b"]
    metrics["stress_started__flow__a"]["values"]["count"] = 2
    _ = summary.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="flow__b=0/0"):
        _ = verify_stress(summary)


def test_controller_does_not_certify_a_recovered_worker_crash(tmp_path: Path) -> None:
    evidence = Evidence(tmp_path)
    evidence.collect(["case"])
    for phase in ("setup", "call", "teardown"):
        evidence.record("case", phase, "passed")
    assert evidence.complete
    evidence.lost_workers.append("gw0")
    assert not evidence.complete
    assert not evidence.failed and not evidence.missing


def test_stress_distinguishes_failed_tasks_from_interrupted_iterations(tmp_path: Path) -> None:
    import json

    from scripts.testing.inventory import verify_stress

    counts = {
        "stress_a2a_started": 7, "stress_a2a_completed": 1, "iterations": 5,
        "stress_started__flow__a": 7, "stress_completed__flow__a": 1,
        "stress_submit_error__flow__a": 1, "stress_unexpected_state__flow__a": 2,
        "stress_timeout__flow__a": 1,
    }
    summary = tmp_path / "summary.json"
    metrics = {key: {"values": {"count": n}} for key, n in counts.items()}
    _ = summary.write_text(json.dumps({"stress_cases": ["flow__a"], "metrics": metrics}))
    with pytest.raises(ValueError, match="submit_error=1,unexpected_state=2,timeout=1,unfinished=2"):
        _ = verify_stress(summary)
