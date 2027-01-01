"""Independent source inventory and reconciliation for managed runs."""

from __future__ import annotations

import ast
import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from xml.etree import ElementTree

from pydantic import BaseModel, Field, TypeAdapter

from scripts.testing.paths import read_collection

_TEST = re.compile(rb"(?m)^\s*(?:async\s+)?def\s+test_")


def functional_steps() -> set[str]:
    """All test suites and receipts required for the functional time budget."""
    from scripts.testing.profiles import device_cases

    required = {
        "stack", "pytest", "evidence", "desktop-matrix", "sandbox-matrix", "sandbox-kit",
        "web-prepare", "mobile-prepare", "ios-driver", "sdk-build", "sdk-test", "desktop-prepare", "desktop-binary",
        "desktop-updater", "android-fcm",
    }
    for target in ("sandbox-rust", "router-rust", "native-rust", "desktop-rust", "desktop-doc"):
        required.update((target, f"{target}-list", f"{target}-evidence"))
    for suite in ("node", "unit", "browser", "touch"):
        required.update((suite, f"{suite}-evidence"))
    for platform in ("ios", "android"):
        for case in device_cases(platform):
            name = f"{platform}-{case.name}"
            required.add(name)
            if case.pytest_paths:
                required.add(f"{name}-evidence")
    return required


def stress_steps() -> set[str]:
    from scripts.testing.profiles import STRESS_PROFILES

    return {
        "k6-build",
        *(f"k6-{profile}{suffix}" for profile in STRESS_PROFILES for suffix in ("-wait", "", "-evidence")),
    }


def required_full_steps() -> set[str]:
    """Load, audits and reporting remain mandatory for a full pass."""
    from scripts.gates.registry import GATES

    required = functional_steps() | stress_steps() | {
        "stack-wait", "resources", "cleanup", "coverage-reset", "coverage", "files-matrix",
        "ui-typecheck", "ruff", "basedpyright", "lint-router", "lint-native", "lint-sandbox", "capabilities", "wire",
        "lighthouse", "worktracker-load", "worktracker-load-evidence",
        "kata_load", "sandbox_load", "latency-hot", "latency-transport",
    }
    # MobileDiscoveryTest is part of the pytest collection.
    required.update(f"gate-{gate.name}" for gate in GATES if gate.name != "repo.mobile_stores")
    return required


class StressMetric(BaseModel):
    values: dict[str, float]


class StressReport(BaseModel):
    stress_cases: list[str]
    metrics: dict[str, StressMetric]


def verify_stress(path: Path) -> int:
    report = StressReport.model_validate_json(path.read_bytes(), strict=True)
    metrics = report.metrics
    branches = set(report.stress_cases)
    if not branches or "" in branches or len(branches) != len(report.stress_cases):
        raise ValueError("invalid k6 case inventory")

    def count(name: str) -> int:
        if name not in metrics:
            return 0
        value = metrics[name].values.get("count")
        if value is None or not value.is_integer() or value < 0:
            raise ValueError(f"invalid k6 count for {name}")
        return int(value)

    started = count("stress_a2a_started")
    completed = count("stress_a2a_completed")
    iterations = count("iterations")
    dropped = count("dropped_iterations")
    outcomes = ("submit_error", "unexpected_state", "timeout")
    prefixes = tuple(f"stress_{kind}__" for kind in ("started", "completed", *outcomes))
    observed = {
        name.split("__", 1)[1] for name in metrics if name.startswith(prefixes)
    }
    explanations: list[str] = []
    branch_starts = 0
    problems = [f"unexpected={branch}" for branch in sorted(observed - branches)]
    for branch in sorted(branches):
        sent = count(f"stress_started__{branch}")
        done = count(f"stress_completed__{branch}")
        branch_starts += sent
        failures = {kind: count(f"stress_{kind}__{branch}") for kind in outcomes}
        remaining = sent - done - sum(failures.values())
        if not sent or done != sent or remaining:
            problems.append(f"{branch}={done}/{sent}")
            failures["unfinished" if remaining >= 0 else "excess"] = abs(remaining)
            breakdown = ",".join(f"{key}={value}" for key, value in failures.items() if value)
            if breakdown:
                explanations.append(f"{branch}({breakdown})")
    if branch_starts != started:
        problems.append(f"branch starts={branch_starts}/{started}")
    if problems or not started or dropped or started != completed or started != iterations:
        detail = " ".join(problems + explanations)
        raise ValueError(f"k6 {started=} {completed=} {iterations=} {dropped=} {detail}".rstrip())
    return completed


class Receipt(BaseModel):
    collected: int
    executed: int
    unavailable_models: dict[str, str] = Field(default_factory=dict)
    failed: list[str]
    lost_workers: list[str]
    missing: list[str]
    complete: bool
    duplicates: int
    unexpected: list[str]
    phases: dict[str, list[tuple[str, str]]]
    subtests: dict[str, list[str]]


class PytestCounts(BaseModel):
    """Each collected node counts once. UI and subtests are not extra pytest cases."""

    collected: int
    passed: int | None
    failed: int
    skipped: int
    unfinished: int
    not_collected: list[str] = Field(default_factory=list)
    ui_collected: int
    ui_passed: int | None
    subtests: int | None
    verified: bool

    def describe(self) -> str:
        from scripts.testing.progress import fraction

        result = fraction(self.passed, self.collected) if self.passed is not None else f"?/{self.collected}"
        if self.not_collected:
            parts = [f"не собрано {len(self.not_collected)}", f"прошли {self.passed if self.passed is not None else '?'} из {self.collected} собранных"]
        else:
            parts = [f"прошли {result}"]
        if self.ui_collected:
            parts.append(f"из них UI {self.ui_passed if self.ui_passed is not None else '?'}/{self.ui_collected}")
        parts.extend((f"ошибки {self.failed}", f"пропущено {self.skipped}", f"не завершено {self.unfinished}"))
        if self.subtests:
            parts.append(f"подпроверок {self.subtests}")
        parts.append("сверено с JUnit" if self.verified else "НЕ ПОДТВЕРЖДЕНО")
        return " · ".join(parts)


def pytest_counts(
    directory: Path, verified: Receipt | None, inventory: PytestInventory | None = None,
) -> PytestCounts | None:
    """Only verify_pytest can issue a verified receipt. Partial counts are diagnostic."""
    from scripts.testing.evidence import failed_nodes
    from scripts.testing.progress import PhaseLog

    if verified is not None:
        ui = {node for node in verified.phases if node.startswith("tests/ui/")}
        omitted = verified.unavailable_models.keys()
        return PytestCounts(
            collected=verified.collected, passed=verified.executed, failed=0, skipped=len(omitted), unfinished=0,
            ui_collected=len(ui), ui_passed=len(ui - omitted), subtests=sum(map(len, verified.subtests.values())), verified=True,
        )
    collection = read_collection(directory)
    if collection is None:
        return None
    ids = set(collection)
    path = directory / "results.json"
    receipt = Receipt.model_validate_json(path.read_bytes(), strict=True) if path.is_file() else None
    ui = {node for node in ids if node.startswith("tests/ui/")}
    if receipt is None:
        log = PhaseLog()
        log.update(directory, final=True)
        done = ids & log.finished
        failed = done & log.failed
        skipped = (done & log.skipped) - failed
        passed = None
    else:
        done = {node for node in ids if any(phase == "teardown" for phase, _ in receipt.phases.get(node, ()))}
        bad = done.intersection(failed_nodes(receipt.phases, receipt.subtests))
        skipped = set[str]()
        for node in bad:
            outcomes = {outcome for _, outcome in receipt.phases[node]}
            outcomes.update(receipt.subtests.get(node, ()))
            if "skipped" in outcomes and outcomes <= {"passed", "skipped"}:
                skipped.add(node)
        failed = bad - skipped
        passed = done - bad
    return PytestCounts(
        collected=len(ids), passed=None if passed is None else len(passed),
        not_collected=inventory.missing(collection) if inventory is not None else [],
        failed=len(failed), skipped=len(skipped), unfinished=len(ids - done),
        ui_collected=len(ui), ui_passed=None if passed is None else len(passed & ui),
        subtests=sum(map(len, receipt.subtests.values())) if receipt else None,
        verified=False,
    )


def _interrupted_progress(directory: Path, ids: list[str]) -> str:
    """Worker timings diagnose an interrupted run. They can never certify it."""
    from scripts.testing.progress import PhaseLog, describe_phase

    log = PhaseLog()
    log.update(directory, final=True)
    # A worker can die before its first phase report. Preserve its last heartbeat.
    active: list[str] = []
    for pulse in log.active(directory):
        log.seen.add(pulse["nodeid"])
        active.append(describe_phase(pulse))
    expected = set(ids)
    return (
        f"Missing results.json. Worker logs: collected={len(ids)} teardown={len(expected & log.finished)} "
        + f"unfinished={len((expected & log.seen) - log.finished)} unseen={len(expected - log.seen)} "
        + f"unexpected={len(log.seen - expected)} malformed={log.damaged}"
        + (f" active={','.join(active)}" if active else "")
    )


def verify_pytest(root: Path, directory: Path, inventory: PytestInventory) -> Receipt:
    """Check the controller, collected IDs and independent JUnit output together."""
    from scripts.testing.evidence import NODE_PROPERTY, SUBTEST_PROPERTY, failed_nodes
    from scripts.testing.local_models import MODEL_SKIP_PROPERTY

    ids = read_collection(directory)
    if ids is None:
        raise ValueError("pytest не завершил сбор тестов · нет списка в collected.json")
    receipt = directory / "results.json"
    if not receipt.is_file():
        raise ValueError(_interrupted_progress(directory, ids))
    summary = Receipt.model_validate_json(receipt.read_bytes(), strict=True)
    if summary.lost_workers:
        raise ValueError(f"Lost pytest workers: {summary.lost_workers}")
    inventory.require_unchanged(root)
    missing = inventory.missing(ids)
    if missing:
        raise ValueError(f"Missing pytest cases ({len(missing)}): {missing[:10]}")
    if (
        not ids
        or not summary.complete
        or summary.failed
        or summary.missing
        or summary.duplicates
        or summary.unexpected
        or not len(ids) == len(set(ids)) == summary.collected == summary.executed + len(summary.unavailable_models)
        or set(ids) != summary.phases.keys()
        or failed_nodes(summary.phases, summary.subtests, summary.unavailable_models)
    ):
        raise ValueError(f"Incomplete pytest results in {directory}")
    report = ElementTree.parse(directory / "junit.xml")
    junit_ids: list[str] = []
    for case in report.iter("testcase"):
        properties = case.findall(f"./properties/property[@name='{NODE_PROPERTY}']")
        if len(properties) != 1:
            raise ValueError(f"JUnit case lacks a unique nodeid in {directory}")
        node = properties[0].get("value", "")
        counts = case.findall(f"./properties/property[@name='{SUBTEST_PROPERTY}']")
        expected = len(summary.subtests.get(node, ()))
        if [count.get("value") for count in counts] != ([str(expected)] if expected else []):
            raise ValueError(f"JUnit subtest count differs for {node} in {directory}")
        reason = summary.unavailable_models.get(node)
        recorded = case.findall(f"./properties/property[@name='{MODEL_SKIP_PROPERTY}']")
        messages = [skip.get("message") for skip in case.findall("./skipped")]
        if messages != ([reason] if reason else []) or [prop.get("value") for prop in recorded] != messages:
            raise ValueError(f"JUnit skip differs for {node} in {directory}")
        junit_ids.append(node)
    if Counter(junit_ids) != Counter(ids) or len(report.findall(".//skipped")) != len(summary.unavailable_models) or any(
        report.find(f".//{tag}") is not None for tag in ("failure", "error")
    ):
        raise ValueError(f"JUnit differs from pytest results in {directory}")
    return summary


def fixture_decorator(decorator: ast.expr) -> bool:
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    return (isinstance(target, ast.Attribute) and target.attr in {"fixture", "yield_fixture"}) or (
        isinstance(target, ast.Name) and target.id in {"fixture", "yield_fixture"}
    )


def declared_tests(body: list[ast.stmt], prefix: str) -> Iterator[str]:
    """Walk test scopes only. A nested function inside a test is not a case."""
    for node in body:
        if isinstance(node, ast.ClassDef):
            yield from declared_tests(node.body, f"{prefix}::{node.name}")
        elif (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
            and not any(fixture_decorator(d) for d in node.decorator_list)
        ):
            yield f"{prefix}::{node.name}"


class PytestInventory(BaseModel):
    """Independent source snapshot, bound to the selected files before collection."""

    paths: tuple[str, ...]
    sources: dict[str, str]
    cases: list[str]

    def missing(self, collected: list[str]) -> list[str]:
        found = set(collected)
        # Preserve exact parameter IDs, including those containing "::".
        for nodeid in collected:
            case = nodeid.partition("[")[0]
            while "::" in case:
                found.add(case)
                case = case.rpartition("::")[0]
        return sorted(set(self.cases) - found)

    def require_unchanged(self, root: Path) -> None:
        current = {
            module.relative_to(root).as_posix(): hashlib.sha256(module.read_bytes()).hexdigest()
            for module in _pytest_modules(root, self.paths) if module.is_file()
        }
        changed = sorted(
            path for path in self.sources.keys() | current.keys() if self.sources.get(path) != current.get(path)
        )
        if changed:
            raise ValueError(f"Pytest sources changed during run ({len(changed)}): {changed[:10]}")


def _pytest_modules(root: Path, paths: tuple[str, ...]) -> dict[Path, list[str]]:
    from scripts.testing.profiles import device_cases

    devices = {
        path for platform in ("ios", "android")
        for case in device_cases(platform) for path in case.pytest_paths
    }
    selected: dict[Path, list[str]] = defaultdict(list)
    for target in paths:
        path = root / target.partition("::")[0]
        if path.is_dir():
            for module in path.rglob("*.py"):
                if module.relative_to(root).as_posix() not in devices:
                    selected[module].append(module.relative_to(root).as_posix())
        else:
            selected[path].append(target)

    return selected


def pytest_inventory(root: Path, paths: tuple[str, ...]) -> PytestInventory:
    from scripts.testing.profiles import intersects

    sources: dict[str, str] = {}
    cases = {node for node in paths if "::" in node}
    for module, targets in _pytest_modules(root, paths).items():
        relative = module.relative_to(root).as_posix()
        source = module.read_bytes()
        sources[relative] = hashlib.sha256(source).hexdigest()
        if not _TEST.search(source):
            continue
        scope = tuple(targets)
        tree = ast.parse(source, filename=str(module))
        for name, count in Counter(declared_tests(tree.body, relative)).items():
            if not intersects(scope, name):
                continue
            if count > 1:
                raise ValueError(f"Shadowed pytest case: {name}")
            cases.add(name)
    return PytestInventory(paths=paths, sources=sources, cases=sorted(cases))


def capture_pytest_inventory(root: Path, directory: Path, paths: tuple[str, ...]) -> PytestInventory:
    """Freeze the selection before starting pytest. A run directory cannot be reused."""
    inventory = pytest_inventory(root, paths)
    with (directory / "inventory.json").open("x", encoding="utf-8") as output:
        _ = output.write(inventory.model_dump_json())
    return inventory


def _files(root: Path, directory: str, pattern: str = "*.spec.ts") -> set[str]:
    return {path.relative_to(root).as_posix() for path in (root / directory).rglob(pattern)}


def _rust_cases(path: Path, *, listing: bool, filtered: bool) -> dict[str, set[str]]:
    """Read cargo's named targets and libtest's explicit pretty output, including empty targets."""
    targets: dict[str, set[str]] = {}
    current = ""
    count = None
    for line in path.read_text().splitlines():
        header = line.strip()
        if header.startswith(("Running ", "Doc-tests ")):
            if current or header in targets:
                raise ValueError(f"Duplicate or unfinished Rust target: {current or header}")
            current = header
            targets[current] = set()
            count = None
        elif current:
            case = re.fullmatch(r"(.+): test" if listing else r"test (.+) \.\.\. ok", line)
            if case:
                name = case[1]
                if name in targets[current]:
                    raise ValueError(f"Duplicate Rust test: {current} {name}")
                targets[current].add(name)
            elif listing:
                if match := re.fullmatch(r"(\d+) tests?, 0 benchmarks?", line):
                    if int(match[1]) != len(targets[current]):
                        raise ValueError(f"Incorrect Rust inventory: {current}")
                    current = ""
            elif start := re.fullmatch(r"running (\d+) tests?", line):
                count = int(start[1])
            elif line.startswith("test result:"):
                result = re.match(
                    r"test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; (\d+) filtered out;",
                    line,
                )
                if (
                    not result or int(result[1]) != count or count != len(targets[current])
                    or (not filtered and int(result[2]))
                ):
                    raise ValueError(f"Incomplete Rust results: {current}")
                current = ""
    if current or not targets:
        raise ValueError(f"Missing Rust output in {path}: {current}")
    return targets


def verify_rust(
    listing: Path, log: Path, *, docs_only: bool = False, filtered: bool = False,
) -> int:
    expected = _rust_cases(listing, listing=True, filtered=filtered)
    actual = _rust_cases(log, listing=False, filtered=filtered)
    if expected.keys() != actual.keys():
        raise ValueError(f"Rust targets differ: {sorted(expected.keys() ^ actual.keys())}")
    for target, names in expected.items():
        if names != actual[target]:
            raise ValueError(f"Rust cases differ for {target}: {sorted(names ^ actual[target])}")
    count = sum(map(len, expected.values()))
    if not count and not (docs_only and all(key.startswith("Doc-tests ") for key in expected)):
        raise ValueError("No Rust tests collected")
    return count


def node_sources(root: Path) -> list[str]:
    return sorted(
        path.relative_to(root).as_posix()
        for path in (root / "tests" / "scripts").rglob("*.test.*")
        if path.suffix in {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}
    )


def verify_node(root: Path, receipt: Path, sources: list[str]) -> int:
    report = ElementTree.parse(receipt)
    cases = report.findall(".//testcase")
    if any(report.find(f".//{tag}") is not None for tag in ("failure", "error", "skipped")):
        raise ValueError("Skipped or failed Node tests")
    found = {(root / case.get("file", "")).relative_to(root).as_posix() for case in cases}
    if not sources or found != set(sources):
        raise ValueError(f"Node files differ: {sorted(set(sources) ^ found)}")
    return len(cases)


def expected_web(root: Path, name: str) -> set[tuple[str, str]]:
    if name == "unit":
        return {("node", path) for path in _files(root, "tests/frontend_core/unit")}
    if name == "browser":
        sources = (
            _files(root, "tests/frontend_core/browser")
            | _files(root, "tests/ui/design-system/components", "contract.spec.ts")
            | _files(root, "tests/ui/design-system/flows")
        )
        return {("chromium", path) for path in sources}
    if name != "touch":
        raise ValueError(name)
    shared = TypeAdapter(list[str]).validate_json(Path(__file__).with_name("touch-shared.json").read_bytes(), strict=True)
    touch = _files(root, "tests/frontend_core/touch")
    if not shared or len(shared) != len(set(shared)) or touch.intersection(shared):
        raise ValueError("Empty or duplicate touch spec inventory")
    touch.update(shared)
    return {(browser, path) for browser in ("chromium", "webkit") for path in touch}


class BrowserFailure(BaseModel):
    message: str = ""
    stack: str = ""

    def summary(self) -> str:
        # Keep the first diagnostic and a project frame, not the full browser dump.
        first = self.message.partition("\n")[0]
        detail = " ".join(first.split())[:200]
        source = re.search(r"\b(?:apps|core|tests)/[\w./-]+\.[jt]s:\d+(?::\d+)?", self.stack)
        if source:
            detail = f"{detail} [{source[0]}]"
        return f" · {detail}" if detail else ""


class BrowserTest(BaseModel):
    name: str
    passed: bool = False
    skipped: bool = False
    error: BrowserFailure | str | None = None


def _unique_cases(file: str, names: Iterator[tuple[str, ...]]) -> int:
    seen: set[tuple[str, ...]] = set()
    for name in names:
        if name in seen:
            raise ValueError(f"Duplicate test in {file}: {' / '.join(part for part in name if part)}")
        seen.add(name)
    return len(seen)


class Suite(BaseModel):
    name: str = ""
    tests: list[BrowserTest]
    suites: list[Suite]

    def successful_tests(self, parents: tuple[str, ...] = ()) -> Iterator[tuple[str, ...]]:
        path = (*parents, self.name) if self.name else parents
        for test in self.tests:
            case = (*path, test.name)
            if test.skipped or not test.passed:
                status = "SKIPPED" if test.skipped else "FAILED"
                detail = test.error.summary() if isinstance(test.error, BrowserFailure) else ""
                raise ValueError(f"{status} {' / '.join(case)}{detail}")
            yield case
        for suite in self.suites:
            yield from suite.successful_tests(path)


class Session(BaseModel):
    file: str
    browser: str
    passed: bool
    errors: list[object] = Field(default_factory=list)
    results: Suite | None = None


class Assertion(BaseModel):
    fullName: str
    status: str


class UnitFile(BaseModel):
    name: Path
    assertionResults: list[Assertion]


class UnitReport(BaseModel):
    testResults: list[UnitFile]


def verify_web(root: Path, name: str, receipt: Path) -> int:
    expected = expected_web(root, name)
    actual: Counter[tuple[str, str]] = Counter()
    count = 0
    if name == "unit":
        for file in UnitReport.model_validate_json(receipt.read_bytes()).testResults:
            if not file.assertionResults or any(
                item.status != "passed" for item in file.assertionResults
            ):
                raise ValueError(f"Unverified assertions in {file.name}")
            actual["node", file.name.relative_to(root).as_posix()] += 1
            count += _unique_cases(str(file.name), ((item.fullName,) for item in file.assertionResults))
    else:
        failed: list[str] = []
        for session in TypeAdapter(list[Session]).validate_json(receipt.read_bytes(), strict=True):
            actual[session.browser, session.file] += 1
            source = f"{session.browser}/{session.file}"
            if not session.results:
                failed.append(source)
                continue
            try:
                tests = _unique_cases(source, session.results.successful_tests())
            except ValueError as error:
                failed.append(f"{source} ({error})")
                continue
            if not session.passed or session.errors or not tests:
                failed.append(source)
            count += tests
        if failed:
            raise ValueError(f"Empty or failed sessions ({len(failed)}): {', '.join(failed)}")
    if not expected or actual != Counter(expected):
        raise ValueError(
            f"missing {sorted(expected - actual.keys())}, unexpected {actual - Counter(expected)}"
        )
    return count
