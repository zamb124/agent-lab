"""Run the mapped file scenarios and reject partial, skipped or stale evidence."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import NotRequired, TypedDict
from xml.etree import ElementTree

from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "docs/research/files-architecture-plan.md"
MATRIX = ROOT / "tests/files/acceptance.json"
RESULT = ROOT / "reports/files-acceptance"
MINIMUM = 120


class CaseEvidence(TypedDict):
    expected: str
    tests: list[str]
    unverified_tests: list[str]
    passed: bool


class AcceptanceReport(TypedDict):
    tree: str
    tree_after: str
    errors: list[str]
    matrix_passed: bool
    total: int
    mapped: int
    passed: int
    tests_run: int
    cases: dict[str, CaseEvidence]
    live_provider: NotRequired[str | None]
    live_model: NotRequired[str | None]


def git_environment() -> dict[str, str]:
    """Use the repository at cwd even when invoked by a Git hook or a parent test."""
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def tree_digest(root: Path) -> str:
    """Fingerprint tracked and untracked project files, including uncommitted edits."""
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        env=git_environment(),
    )
    digest = hashlib.sha256()
    for relative in sorted(set(paths.split(b"\0")) - {b""}):
        path = root / os.fsdecode(relative)
        if path.is_symlink():
            content = hashlib.sha256(b"link:" + os.fsencode(os.readlink(path)))
        elif path.is_file():
            with path.open("rb") as stream:
                content = hashlib.file_digest(stream, "sha256")
        else:
            continue
        digest.update(relative + b"\0")
        digest.update(str(path.lstat().st_mode).encode("ascii") + b"\0")
        digest.update(content.digest())
    return digest.hexdigest()


def _plan_rows(text: str) -> dict[str, tuple[str, str]]:
    cases: dict[str, tuple[str, str]] = {}
    for line in text.splitlines():
        if re.match(r"^\| [A-Z][0-9]{2} \|", line):
            _, code, action, expectation, _ = (part.strip() for part in line.split("|", 4))
            if code in cases or not expectation:
                raise ValueError(f"Duplicate or incomplete scenario: {code}")
            cases[code] = action, expectation
    return cases


def plan_cases(text: str) -> dict[str, str]:
    cases = {code: expected for code, (_, expected) in _plan_rows(text).items()}
    if len(cases) < MINIMUM:
        raise ValueError(f"Expected at least {MINIMUM} scenarios, got {len(cases)}")
    return cases


def _unique_pairs(pairs: list[tuple[str, list[str]]]) -> dict[str, list[str]]:
    if len(pairs) != len(dict(pairs)):
        raise ValueError("Duplicate scenario in acceptance matrix")
    return dict(pairs)


def review(
    cases: dict[str, str],
    mapping: dict[str, list[str]],
    xml: str,
    *,
    before: str,
    after: str,
    exit_code: int,
) -> AcceptanceReport:
    errors: list[str] = []
    if not before or before != after:
        errors.append("tree_changed")
    if exit_code:
        errors.append(f"pytest_exit_{exit_code}")
    errors.extend(f"unknown:{code}" for code in sorted(mapping.keys() - cases.keys()))
    counts: Counter[str] = Counter()
    failed: set[str] = set()
    if xml:
        root = ElementTree.fromstring(xml)
        for test in root.iter("testcase"):
            name = test.get("classname", "") + "::" + test.get("name", "")
            counts[name] += 1
            if any(
                child.tag in {"skipped", "failure", "error", "rerunFailure", "rerunError"}
                for child in test
            ):
                failed.add(name)
        for suite in root.iter("testsuite"):
            if int(suite.get("tests", "-1")) != len(suite.findall("testcase")):
                errors.append("incomplete_suite")
            if any(int(suite.get(key, "0")) for key in ("failures", "errors", "skipped")):
                errors.append("unclean_suite")
    if not counts:
        errors.append("no_results")
    errors.extend(f"not_passed:{name}" for name in sorted(failed))
    rows: dict[str, CaseEvidence] = {}
    for code, expected in cases.items():
        required = mapping.get(code, [])
        missing = [name for name in required if counts[name] != 1 or name in failed]
        if not required or missing or len(required) != len(set(required)):
            errors.append(f"unverified:{code}")
        rows[code] = {
            "expected": expected,
            "tests": required,
            "unverified_tests": missing,
            "passed": bool(required)
            and not missing
            and before == after
            and bool(before)
            and len(required) == len(set(required)),
        }
    return {
        "tree": before,
        "tree_after": after,
        "errors": errors,
        "matrix_passed": not errors,
        "total": len(cases),
        "mapped": sum(bool(mapping.get(code)) for code in cases),
        "passed": sum(row["passed"] is True for row in rows.values()),
        "tests_run": sum(counts.values()),
        "cases": rows,
    }


def scenario_report(plan: str, result: AcceptanceReport) -> str:
    """Publish the same verdict and evidence as report.json, including missing cases."""
    rows = result["cases"]
    actions = _plan_rows(plan)
    verdict = "Проверка сценариев пройдена" if result["matrix_passed"] else "Выпуск заблокирован"
    lines = [
        f"# Файлы Linnex · {verdict}", "",
        f"Подтверждено **{result['passed']} из {result['total']}**. "
        + f"Тестов в JUnit — {result['tests_run']}.", "",
        f"Отпечаток проверяемых файлов — `{result['tree']}`.", "",
        "Полный прогон проекта через `make test` проверяется отдельно.", "",
    ]
    provider, model = result.get("live_provider"), result.get("live_model")
    if provider and model:
        lines.extend([f"Для сетевых проверок выбрана модель `{provider}:{model}`.", ""])
    failures = [item for item in result["errors"] if not item.startswith("unverified:")]
    if failures:
        lines.extend(["## Ошибки прогона", "", *(f"- `{item}`" for item in failures), ""])
    if result["tree"] != result["tree_after"]:
        lines.extend(["Во время проверки файлы изменились. Нужен повторный прогон.", ""])
    for status, title in (
        ("missing", "Без полного покрытия"),
        ("retry", "Нужна повторная проверка"),
        ("verified", "Подтверждено"),
    ):
        entries: list[str] = []
        for code, row in rows.items():
            state = "verified" if row["passed"] else "retry" if row["tests"] else "missing"
            if state != status:
                continue
            tests = row["unverified_tests"] or row["tests"]
            evidence = "<br>".join(f"`{name}`" for name in tests) or "—"
            entries.append(f"| {code} | {actions[code][0]} | {row['expected']} | {evidence} |")
        if entries:
            lines.extend([
                f"## {title} · {len(entries)}", "",
                "| № | Действие | Критерий | Проверки |", "|---|---|---|---|", *entries, "",
            ])
    return "\n".join(lines)


def matrix_modules(mapping: dict[str, list[str]]) -> list[str]:
    """Resolve JUnit class names to their owning pytest modules without importing them."""
    modules: set[str] = set()
    for name in {entry.partition("::")[0] for entries in mapping.values() for entry in entries}:
        if not re.fullmatch(r"tests(?:\.\w+)+", name):
            raise ValueError(f"Invalid JUnit class name: {name}")
        path = Path(*name.split("."))
        while path.parent != Path("."):
            candidate = path.with_suffix(".py")
            if (ROOT / candidate).is_file():
                modules.add(candidate.as_posix())
                break
            path = path.parent
        else:
            raise ValueError(f"No pytest module for {name}")
    if not modules:
        raise ValueError("Expected at least one pytest module")
    return sorted(modules)


def _mapping() -> dict[str, list[str]]:
    return TypeAdapter(dict[str, list[str]]).validate_python(
        json.loads(MATRIX.read_text(), object_pairs_hook=_unique_pairs), strict=True
    )


def verify_report(directory: Path, junit: Path, *, before: str, after: str, exit_code: int) -> int:
    directory.mkdir(exist_ok=True, parents=True)
    report = directory / "report.json"
    summary = directory / "scenarios.md"
    plan = PLAN.read_text()
    cases = plan_cases(plan)
    mapping = _mapping()
    result = review(
        cases,
        mapping,
        junit.read_text() if junit.is_file() else "",
        before=before,
        after=after,
        exit_code=exit_code,
    )
    result["live_provider"] = os.environ.get("FILES_LIVE_PROVIDER")
    result["live_model"] = os.environ.get("FILES_LIVE_MODEL")
    _ = report.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    _ = summary.write_text(scenario_report(plan, result))
    print(f"Verified {result['passed']}/{result['total']}, mapped {result['mapped']}, tests {result['tests_run']}")
    print(report)
    return 0 if result["matrix_passed"] else 1


def main() -> int:
    RESULT.mkdir(exist_ok=True, parents=True)
    report = RESULT / "report.json"
    junit = RESULT / "junit.xml"
    summary = RESULT / "scenarios.md"
    summary.unlink(missing_ok=True)
    report.unlink(missing_ok=True)
    junit.unlink(missing_ok=True)
    before = tree_digest(ROOT)
    mapping = _mapping()
    command = [
        sys.executable,
        "-m",
        "pytest",
        "--wait-for-stack",
        "-n1",
        "-q",
        "--tb=short",
        "--junitxml",
        str(junit),
        *matrix_modules(mapping),
    ]
    completed = subprocess.run(command, cwd=ROOT, check=False)
    return verify_report(RESULT, junit, before=before, after=tree_digest(ROOT), exit_code=completed.returncode)


if __name__ == "__main__":
    sys.exit(main())
