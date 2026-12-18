"""The project matrix must never turn green on missing or obsolete evidence."""

import json
import subprocess
from pathlib import Path

import pytest

from scripts.testing.file_acceptance import (
    MATRIX,
    PLAN,
    git_environment,
    matrix_modules,
    plan_cases,
    review,
    scenario_report,
    tree_digest,
)

_CASES = {"Q01": "all cases"}
_TEST = "tests.example::test_example"
_MAPPING = {"Q01": [_TEST]}


def _xml(content: str = "") -> str:
    return f'<testsuite tests="1"><testcase classname="tests.example" name="test_example">{content}</testcase></testsuite>'


def test_plan_and_matrix_agree() -> None:
    assert set(plan_cases(PLAN.read_text())) == set(json.loads(MATRIX.read_text()))


def test_junit_class_and_function_share_one_pytest_module() -> None:
    module = "tests.scripts.test_file_acceptance"
    mapping = {"Q01": [f"{module}.TestCase::test_method", f"{module}::test_function"]}
    assert matrix_modules(mapping) == ["tests/scripts/test_file_acceptance.py"]
    assert matrix_modules(json.loads(MATRIX.read_text()))
    with pytest.raises(ValueError, match="No pytest module"):
        matrix_modules({"Q01": ["tests.missing_module.TestCase::test_method"]})


def test_missing_or_skipped_evidence_blocks_acceptance() -> None:
    for mapping, xml in [
        ({}, _xml()),
        ({"Q01": []}, _xml()),
        ({"Q02": [_TEST]}, _xml()),
        ({"Q01": ["tests.other::test_missing"]}, _xml()),
        (_MAPPING, _xml("<skipped/>")),
        (_MAPPING, ""),
        (_MAPPING, '<testsuite tests="1"/>'),
    ]:
        result = review(_CASES, mapping, xml, before="original", after="original", exit_code=0)
        assert not result["matrix_passed"]
    with pytest.raises(ValueError):
        plan_cases("| A01 | input | expected |")
    assert review(_CASES, _MAPPING, _xml(), before="a", after="a", exit_code=0)["matrix_passed"]


def test_stale_tree_and_unrelated_failures_block_acceptance(tmp_path: Path) -> None:
    subprocess.run(
        ["git", "init", "--quiet"], cwd=tmp_path, check=True, env=git_environment()
    )
    assert (tmp_path / ".git").is_dir()
    candidate = tmp_path / "new.py"
    candidate.write_text("v1")
    before = tree_digest(tmp_path)
    candidate.write_text("v2")
    after = tree_digest(tmp_path)
    assert before != after
    for xml, version, code in [
        (_xml(), after, 0),
        (_xml("<failure/>"), before, 0),
        (_xml(), before, 1),
        (
            f"<testsuites>{_xml()}{_xml('<error/>').replace('test_example', 'test_other')}</testsuites>",
            before,
            0,
        ),
    ]:
        assert not review(_CASES, _MAPPING, xml, before=before, after=version, exit_code=code)[
            "matrix_passed"
        ]


def test_summary_never_reports_stale_or_missing_evidence_as_passed() -> None:
    plan = "| Q01 | Read | all cases |\n| Q02 | Write | stored |"
    result = review(
        {**_CASES, "Q02": "stored"}, _MAPPING, _xml(), before="one", after="two", exit_code=0
    )
    summary = scenario_report(plan, result)
    assert "Выпуск заблокирован" in summary and "Подтверждено **0 из 2**" in summary
    assert "| Q01 | Read | all cases |" in summary and _TEST in summary
    assert "| Q02 | Write | stored | — |" in summary
    assert "## Подтверждено" not in summary
    assert "tree_changed" in summary
    failed = review(_CASES, _MAPPING, _xml("<failure/>"), before="one", after="one", exit_code=1)
    assert f"not_passed:{_TEST}" in scenario_report(plan, failed)
