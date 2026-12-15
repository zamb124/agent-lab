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
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "docs/research/files-architecture-plan.md"
MATRIX = ROOT / "tests/files/acceptance.json"
RESULT = ROOT / "reports/files-acceptance"
MINIMUM = 120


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


def plan_cases(text: str) -> dict[str, str]:
    cases: dict[str, str] = {}
    for line in text.splitlines():
        if re.match(r"^\| [A-Z][0-9]{2} \|", line):
            _, code, _, expectation, _ = (part.strip() for part in line.split("|", 4))
            if code in cases or not expectation:
                raise ValueError(f"Duplicate or incomplete scenario: {code}")
            cases[code] = expectation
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
) -> dict[str, object]:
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
    rows = {}
    for code, expected in cases.items():
        required = mapping.get(code, [])
        if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
            raise ValueError(f"Invalid test list for {code}")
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


def main() -> int:
    RESULT.mkdir(exist_ok=True, parents=True)
    report = RESULT / "report.json"
    junit = RESULT / "junit.xml"
    report.unlink(missing_ok=True)
    junit.unlink(missing_ok=True)
    before = tree_digest(ROOT)
    cases = plan_cases(PLAN.read_text())
    mapping = json.loads(MATRIX.read_text(), object_pairs_hook=_unique_pairs)
    if not isinstance(mapping, dict):
        raise ValueError("Expected scenario map")
    tests = sorted({entry.partition("::")[0] for entries in mapping.values() for entry in entries})
    if not tests or not all(re.fullmatch(r"tests(?:\.\w+)+", name) for name in tests):
        raise ValueError("Expected qualified pytest module names")
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-n1",
        "-q",
        "--tb=short",
        "--junitxml",
        str(junit),
        *(name.replace(".", "/") + ".py" for name in tests),
    ]
    completed = subprocess.run(command, cwd=ROOT, check=False)
    result = review(
        cases,
        mapping,
        junit.read_text() if junit.is_file() else "",
        before=before,
        after=tree_digest(ROOT),
        exit_code=completed.returncode,
    )
    result["live_provider"] = os.environ.get("FILES_LIVE_PROVIDER")
    result["live_model"] = os.environ.get("FILES_LIVE_MODEL")
    report.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(f"Verified {result['passed']}/{result['total']}, mapped {result['mapped']}, tests {result['tests_run']}")
    print(report)
    return 0 if result["matrix_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
