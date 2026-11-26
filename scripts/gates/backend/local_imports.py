"""Локальные импорты: в `core/` и `apps/` import живёт только на уровне файла (main.mdc § Запреты 4)."""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.gates.kit import REPO_ROOT, report

_ROOTS = ("apps", "core")
_SKIP_PARTS = frozenset({"__pycache__", "node_modules", "vendor", "ui-dist"})


def local_import_errors(label: str, source: str) -> list[str]:
    tree = ast.parse(source, filename=label)
    errors: list[str] = []
    seen: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for child in ast.walk(node):
            if not isinstance(child, (ast.Import, ast.ImportFrom)) or id(child) in seen:
                continue
            seen.add(id(child))
            module = child.module if isinstance(child, ast.ImportFrom) else child.names[0].name
            errors.append(f"{label}:{child.lineno}: локальный импорт {module or '.'} в {node.name}()")
    return errors


def collect_errors(root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    for top in _ROOTS:
        for path in sorted((root / top).rglob("*.py")):
            if _SKIP_PARTS & set(path.parts):
                continue
            label = path.relative_to(root).as_posix()
            errors.extend(local_import_errors(label, path.read_text(encoding="utf-8")))
    return errors


def main() -> int:
    return report("local_imports", collect_errors())


if __name__ == "__main__":
    raise SystemExit(main())
