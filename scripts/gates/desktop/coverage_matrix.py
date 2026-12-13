"""Матрица покрытия Linnex Desktop: каждая фича покрыта тестом, каждый тест существует.

`tests/ui/desktop/coverage.yaml` — реестр «фича → тесты по слоям». Гейт проверяет:
у фичи есть хотя бы один тест на каком-либо слое; каждый pytest nodeid указывает на
существующий файл (и тест в нём); каждый spec-файл существует; строки `planned` —
допустимые пустые покрытия, но фича без единого реального теста вообще — FAIL.
Новая фича без строки в матрице не попадает в репозиторий: матрица — единственный
источник правды о покрытии окна.
"""

from __future__ import annotations

import argparse
import ast
import sys
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from pathlib import Path

from core.types import JsonValue, parse_yaml_value
from scripts.gates.kit import REPO_ROOT, report

MATRIX = REPO_ROOT / "tests" / "ui" / "desktop" / "coverage.yaml"
LAYERS = ("l2", "l3", "l4", "unit")


def _tests_of(entry: Mapping[str, JsonValue]) -> list[str]:
    tests: list[str] = []
    for layer in LAYERS:
        value = entry.get(layer)
        if isinstance(value, list):
            tests.extend(str(item) for item in value)
    return tests


def _definitions(path: Path) -> set[str]:
    return {
        node.name
        for node in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }


def _check_test_ref(ref: str) -> str | None:
    name, _, symbol = ref.partition("::")
    path = REPO_ROOT / name
    if not path.is_file():
        return f"{ref}: файл не существует"
    if name.endswith(".py") and symbol.partition("[")[0] not in _definitions(path):
        return f"{ref}: тест не найден в файле"
    return None


def check_execution(xml: Path, sha: str, required: set[str]) -> list[str]:
    """Принимаем только результаты полного набора Desktop на проверяемой сборке."""
    if not required:
        return ["JUnit: набор обязательных тестов пуст"]
    root = ET.parse(xml).getroot()
    suites = list(root.iter("testsuite"))
    if not sha or not suites or any(s.get("name") != f"desktop-{sha}" for s in suites):
        return ["JUnit: не совпадает версия сборки"]
    passed: set[str] = set()
    seen: set[str] = set()
    errors: list[str] = []
    for case in root.iter("testcase"):
        module = case.get("classname", "").replace(".", "/")
        node = f"{module}.py::{case.get('name', '')}"
        if node in seen:
            errors.append(f"{node}: повторный результат")
        seen.add(node)
        if any(
            child.tag in {"failure", "error", "skipped", "rerunFailure", "rerunError"}
            for child in case
        ):
            errors.append(f"{node}: тест не прошёл с первого раза")
        else:
            passed.update((node, node.partition("[")[0]))
    return errors + [f"{node}: нет результата" for node in sorted(required - passed)]


def main() -> int:
    if not MATRIX.exists():
        return report(
            "desktop.coverage_matrix", [f"{MATRIX.relative_to(REPO_ROOT)}: не существует"]
        )
    raw = parse_yaml_value(MATRIX.read_text(encoding="utf-8"), "coverage.yaml")
    features = raw.get("features") if isinstance(raw, Mapping) else None
    if not isinstance(features, Mapping) or not features:
        return report("desktop.coverage_matrix", ["coverage.yaml: нет mapping features"])
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("--junit", type=Path)
    _ = parser.add_argument("--sha")

    class Arguments(argparse.Namespace):
        junit: Path | None = None
        sha: str | None = None

    args = parser.parse_args(namespace=Arguments())
    if bool(args.junit) != bool(args.sha):
        parser.error("--junit и --sha задаются вместе")
    errors: list[str] = []
    registered: set[str] = set()
    for feature, body in features.items():
        if not isinstance(body, Mapping):
            errors.append(f"{feature}: не mapping")
            continue
        direct = _tests_of(body)
        corners = body.get("corners")
        corner_tests: list[str] = []
        corner_without_test = 0
        if isinstance(corners, list):
            for corner in corners:
                if not isinstance(corner, Mapping):
                    errors.append(f"{feature}: неверный формат сценария")
                    continue
                refs = _tests_of(corner)
                corner_tests.extend(refs)
                if not refs and corner.get("status") not in ("planned", "product-gap"):
                    corner_without_test += 1
        for ref in direct + corner_tests:
            registered.add(ref)
            problem = _check_test_ref(ref)
            if problem is not None:
                errors.append(f"{feature}: {problem}")
        if not direct and not corner_tests and body.get("status") != "planned":
            errors.append(f"{feature}: ни одного теста ни на одном слое")
        if corner_without_test:
            errors.append(
                f"{feature}: {corner_without_test} корнер-кейса без теста и без status: planned/product-gap"
            )
    required = {
        f"{path.relative_to(REPO_ROOT).as_posix()}::{name}"
        for path in MATRIX.parent.glob("test_*.py")
        for name in _definitions(path)
    }
    if not required:
        errors.append("Нет тестов Desktop")
    definitions = {ref.partition("[")[0] for ref in registered}
    errors.extend(f"{node}: вне реестра" for node in sorted(required - definitions))
    required.update(ref for ref in registered if ref.partition("[")[0] in required)
    if args.junit and args.sha:
        errors.extend(check_execution(args.junit, args.sha, required))
    return report("desktop.coverage_matrix", errors)


if __name__ == "__main__":
    sys.exit(main())
