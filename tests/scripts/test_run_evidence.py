"""Проверка полноты по исходным nodeid контроллера, без разбора имён JUnit."""

from pathlib import Path

import pytest

from core.types import parse_json_object
from scripts.testing.evidence import Evidence
from scripts.testing.inventory import pytest_inventory
from tests.fixtures.clients import ServiceClients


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

    receipt = tmp_path / "touch.json"
    sessions = [
        {
            "file": file,
            "browser": browser,
            "passed": True,
            "results": {"suites": [], "tests": [{"name": "tap", "passed": True}]},
        }
        for browser, file in sorted(expected_web(tmp_path, "touch"))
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

    def verify(second: str, *, errors: bool = False) -> int:
        results = {
            "tests": [],
            "suites": [
                {"name": title, "tests": [{"name": "tap", "passed": True}], "suites": []}
                for title in ("menu", second)
            ],
        }
        _ = receipt.write_text(json.dumps([{
            "file": file, "browser": "chromium", "passed": True, "results": results,
            "errors": [{"message": "unhandled rejection"}] if errors else [],
        }]))
        return verify_web(tmp_path, "browser", receipt)

    assert verify("dialog") == 2
    with pytest.raises(ValueError, match="Duplicate test.*menu / tap"):
        _ = verify("menu")
    with pytest.raises(ValueError, match="failed sessions"):
        _ = verify("dialog", errors=True)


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
    assert len(slots) == len({(case.platform, case.name) for case, _ in cases}) == 16
    for key in ("UI_E2E_WORKER", "LINNEX_SIM_PORT", "LINNEX_ANDROID_PORT"):
        assert len({env[key] for env in slots}) == len(cases)
    assert stress_environment("hard", "reports", "")["URL"] == "http://127.0.0.1:9001"
    with pytest.raises(ValueError):
        _ = stress_environment("prod", "reports", "")


def test_command_result_preserves_observable_differences() -> None:
    from tests.realtime.contracts import CommandResult

    normalize = CommandResult(frozenset({"updated_at"})).normalize
    ws = {"items": [{"title": "task-ws", "status": "open", "updated_at": 1}]}
    rest = {"items": [{"title": "task-rest", "status": "open", "updated_at": 2}]}
    assert normalize(ws) == normalize(rest)
    rest["items"][0]["status"] = "done"
    assert normalize(ws) != normalize(rest)
    assert normalize("item-restore") == "item-restore"


def test_live_scope_is_private_to_a_ui_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from scripts.testing.run import Run

    monkeypatch.setenv("TEST_LIVE_SCOPE", "test_e2e_live" + "a" * 32)
    monkeypatch.setenv("TEST_LIVE_MODEL", "auto")
    assert "TEST_LIVE_SCOPE" not in Run("router", reports=tmp_path).env
    ui = Run("tests/ui/e2e/test_flows_node_assistant.py", reports=tmp_path)
    assert ui.env["TEST_LIVE_SCOPE"] == f"test_e2e_live{ui.id}"
    monkeypatch.delenv("TEST_LIVE_MODEL")
    assert "TEST_LIVE_SCOPE" not in Run("ui", reports=tmp_path).env


def test_worker_budget_includes_ui_paths_and_honours_explicit_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    from scripts.testing.run import Run

    monkeypatch.setenv("WORKERS", "auto")
    monkeypatch.setattr("os.process_cpu_count", lambda: 14)
    monkeypatch.setattr("os.sysconf", {"SC_PHYS_PAGES": 1 << 24, "SC_PAGE_SIZE": 4096}.__getitem__)
    assert Run("tests/scripts", reports=tmp_path).workers == 7
    assert Run("tests/ui/e2e", reports=tmp_path).workers == 4
    assert Run("ui", reports=tmp_path).workers == 4
    monkeypatch.setenv("WORKERS", "6")
    assert Run("tests/ui/e2e", reports=tmp_path).workers == 6
    monkeypatch.setenv("WORKERS", "0")
    with pytest.raises(ValueError, match="WORKERS"):
        _ = Run("ui", reports=tmp_path)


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
        ("", "OK", 121, True, False),
        ("", "OK", 120, True, True),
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
    run.status["browser"] = status
    assert run.finish() == int(status != "OK")
    report = parse_json_object((run.root / "summary.json").read_text())
    assert report["full_passed"] is complete
    assert report["within_120s"] is fast


@pytest.mark.timeout(10)
async def test_step_kills_child_and_reports_timeout(tmp_path: Path) -> None:
    import sys
    from time import monotonic

    from scripts.testing.run import Run

    started = monotonic()
    run = Run("tests/scripts/test_run_evidence.py", reports=tmp_path)
    assert not await run.step(
        "timeout", sys.executable, "-c", "import time; time.sleep(30)", timeout=0.8
    )
    assert run.status["timeout"].startswith("INTERRUPTED")
    assert monotonic() - started < 5.0


async def test_only_immutable_program_ids_cross_workers(tmp_path: Path) -> None:
    import asyncio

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
    for name in ("web", "rust", "desktop-rust", "static"):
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
    outcomes = ["passed", "passed"]
    _ = receipt.write_text(json.dumps({**data, "subtests": {node: outcomes}}))
    with pytest.raises(ValueError, match="JUnit subtest count"):
        _ = verify_pytest(tmp_path, directory, inventory)
    count = f'<property name="{SUBTEST_PROPERTY}" value="2"/>'
    _ = junit.write_text(f"<testsuite>{case.replace(prop, prop + count)}</testsuite>")
    assert verify_pytest(tmp_path, directory, inventory).subtests == {node: outcomes}
    for invalid in (
        {"phases": {node: SUCCESS[:-1]}},
        {"phases": {node: [*SUCCESS, *SUCCESS]}},
        {"subtests": {"unknown": outcomes}},
        {"subtests": {node: []}},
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
        "router-rust", "lint-router", "resources", "desktop-updater",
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
    assert not report["within_120s"]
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
        "class TestOrders:\n"
        "    def test_create(self): pass\n"
        "    async def test_cancel(self): pass\n"
        "def test_other(): pass\n"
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
        "   Doc-tests empty\nrunning 0 tests\n"
        "test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s\n"
    )
    with pytest.raises(ValueError):
        _ = verify_rust(listing, log)
    assert verify_rust(listing, log, docs_only=True) == 0
    _ = log.write_text("")
    with pytest.raises(ValueError):
        _ = verify_rust(listing, log, docs_only=True)
