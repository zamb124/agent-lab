"""Матрица покрытия Linnex Desktop: каждая фича покрыта тестом, каждый тест существует.

`tests/ui/desktop/coverage.yaml` — реестр «фича → тесты по слоям». Гейт проверяет:
у фичи есть хотя бы один тест на каком-либо слое; каждый pytest nodeid указывает на
существующий файл (и тест в нём); каждый spec-файл существует; строки `planned` —
допустимые пустые покрытия, но фича без единого реального теста вообще — FAIL.
Новая фича без строки в матрице не попадает в репозиторий: матрица — единственный
источник правды о покрытии окна.
"""

from __future__ import annotations

import sys

import yaml

from scripts.gates.kit import REPO_ROOT, report

MATRIX = REPO_ROOT / "tests" / "ui" / "desktop" / "coverage.yaml"
LAYERS = ("l2", "l3", "l4", "unit")


def _tests_of(entry: dict[str, object]) -> list[str]:
    tests: list[str] = []
    for layer in LAYERS:
        value = entry.get(layer)
        if isinstance(value, list):
            tests.extend(str(item) for item in value)
    return tests


def _check_test_ref(ref: str) -> str | None:
    """nodeid `path::test` или путь к файлу/spec — файл и символ обязаны существовать."""
    path_text, _, symbol = ref.partition("::")
    path = REPO_ROOT / path_text
    if not path.exists():
        return f"{ref}: файл не существует"
    if symbol and path_text.endswith(".py"):
        source = path.read_text(encoding="utf-8")
        if f"def {symbol}" not in source:
            return f"{ref}: тест не найден в файле"
    return None


def main() -> int:
    if not MATRIX.exists():
        return report("desktop.coverage_matrix", [f"{MATRIX.relative_to(REPO_ROOT)}: не существует"])
    raw = yaml.safe_load(MATRIX.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("features"), dict):
        return report("desktop.coverage_matrix", ["coverage.yaml: нет mapping features"])
    errors: list[str] = []
    for feature, body in raw["features"].items():
        if not isinstance(body, dict):
            errors.append(f"{feature}: не mapping")
            continue
        direct = _tests_of(body)
        corners = body.get("corners")
        corner_tests: list[str] = []
        corner_without_test = 0
        if isinstance(corners, list):
            for corner in corners:
                if not isinstance(corner, dict):
                    continue
                corner_tests.extend(_tests_of(corner))
                if not _tests_of(corner) and corner.get("status") not in ("planned", "product-gap"):
                    corner_without_test += 1
        for ref in direct + corner_tests:
            problem = _check_test_ref(ref)
            if problem is not None:
                errors.append(f"{feature}: {problem}")
        if not direct and not corner_tests and body.get("status") != "planned":
            errors.append(f"{feature}: ни одного теста ни на одном слое")
        if corner_without_test:
            errors.append(
                f"{feature}: {corner_without_test} корнер-кейса без теста и без status: planned/product-gap"
            )
    return report("desktop.coverage_matrix", errors)


if __name__ == "__main__":
    sys.exit(main())
