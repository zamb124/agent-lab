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

_TEST = re.compile(rb"(?m)^\s*(?:async\s+)?def\s+test_")


def required_full_steps() -> set[str]:
    """Independent acceptance criteria, including jobs that never submitted a result."""
    from scripts.gates.registry import GATES
    from scripts.testing.profiles import device_cases

    required = {
        "stack-wait",
        "resources",
        "stack",
        "pytest",
        "evidence",
        "cleanup",
        "coverage-reset",
        "coverage",
        "files-matrix",
        "desktop-matrix",
        "sandbox-matrix",
        "sandbox-kit",
        "web-prepare",
        "ui-typecheck",
        "sdk-build",
        "sdk-test",
        "desktop-prepare",
        "desktop-binary",
        "desktop-updater",
        "ruff",
        "basedpyright",
        "lint-router",
        "lint-sandbox",
        "capabilities",
        "wire",
        "lighthouse",
        "k6-smoke",
        "k6-local",
        "k6-hard",
        "kata_load",
        "sandbox_load",
        "latency-hot",
        "latency-transport",
    }
    for target in ("sandbox-rust", "router-rust", "desktop-rust", "desktop-doc"):
        required.update((target, f"{target}-list", f"{target}-evidence"))
    for suite in ("node", "unit", "browser", "touch", "worktracker-load"):
        required.update((suite, f"{suite}-evidence"))
    # MobileDiscoveryTest is part of the pytest collection.
    required.update(f"gate-{gate.name}" for gate in GATES if gate.name != "repo.mobile_stores")
    for platform in ("ios", "android"):
        for case in device_cases(platform):
            name = f"{platform}-{case.name}"
            required.add(name)
            if case.pytest_paths:
                required.add(f"{name}-evidence")
    return required


class Receipt(BaseModel):
    collected: int
    executed: int
    failed: list[str]
    missing: list[str]
    complete: bool
    duplicates: int
    unexpected: list[str]
    phases: dict[str, list[tuple[str, str]]]
    subtests: dict[str, list[str]]


def verify_pytest(root: Path, directory: Path, inventory: PytestInventory) -> Receipt:
    """Check the controller, collected IDs and independent JUnit output together."""
    from scripts.testing.evidence import NODE_PROPERTY, SUBTEST_PROPERTY, failed_nodes

    summary = Receipt.model_validate_json((directory / "results.json").read_bytes(), strict=True)
    ids = TypeAdapter(list[str]).validate_json(
        (directory / "collected.json").read_bytes(), strict=True
    )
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
        or not len(ids) == len(set(ids)) == summary.collected == summary.executed
        or set(ids) != summary.phases.keys()
        or failed_nodes(summary.phases, summary.subtests)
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
        junit_ids.append(node)
    if Counter(junit_ids) != Counter(ids) or any(
        report.find(f".//{tag}") is not None for tag in ("failure", "error", "skipped")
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
    touch = _files(root, "tests/frontend_core/touch") | {
        "tests/ui/design-system/components/platform-field-array/contract.spec.ts",
        "tests/frontend_core/browser/office/document-editor-stage.spec.ts",
        "tests/frontend_core/browser/stock/tsd-commit-opacity.spec.ts",
    }
    return {(browser, path) for browser in ("chromium", "webkit") for path in touch}


class BrowserTest(BaseModel):
    name: str
    passed: bool = False
    skipped: bool = False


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
        path = (*parents, self.name)
        for test in self.tests:
            if test.skipped or not test.passed:
                raise ValueError("Skipped or failed browser test")
            yield (*path, test.name)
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
            if not session.passed or session.errors or not session.results:
                failed.append(source)
                continue
            try:
                tests = _unique_cases(source, session.results.successful_tests())
            except ValueError as error:
                failed.append(f"{source} ({error})")
                continue
            if not tests:
                failed.append(source)
            count += tests
        if failed:
            raise ValueError(f"Empty or failed sessions ({len(failed)}): {', '.join(failed)}")
    if not expected or actual != Counter(expected):
        raise ValueError(
            f"missing {sorted(expected - actual.keys())}, unexpected {actual - Counter(expected)}"
        )
    return count
