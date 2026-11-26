"""Запрещённые пути: components.py процесса, DI-контейнеры, query-модули, каталоги db сервисов, клиенты flows."""

from __future__ import annotations

from pathlib import Path

from scripts.gates.kit import REPO_ROOT, report

_SKIP_PARTS = frozenset({"__pycache__", "node_modules", "vendor", "ui-dist"})
_FORBIDDEN_FILE_NAMES = frozenset({"dependencies.py", "container.py"})
_FORBIDDEN_DIRS = ("apps/flows/src/clients",)


def collect_errors(root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    for path in sorted((root / "apps").glob("*/components.py")):
        errors.append(f"{path.relative_to(root).as_posix()}: recipes живут в di.py процесса")
    for base in (root / "apps", root / "core"):
        for path in sorted(base.rglob("*")):
            if _SKIP_PARTS & set(path.parts):
                continue
            relative = path.relative_to(root).as_posix()
            if path.is_file() and (path.name in _FORBIDDEN_FILE_NAMES or path.name.endswith("_queries.py")):
                errors.append(f"{relative}: второй объект композиции и query-модуль запрещены")
            elif path.is_dir() and path.name == "repositories" and path.parent.name == "db":
                errors.append(f"{relative}: запросы — @classmethod модели, не репозиторий")
    for path in sorted([*root.glob("apps/*/db"), *root.glob("apps/flows/src/db")]):
        if path.is_dir():
            errors.append(
                f"{path.relative_to(root).as_posix()}: каталог db сервиса запрещён — таблицы в models/, DB-примитивы в core/db"
            )
    for relative in _FORBIDDEN_DIRS:
        if (root / relative).exists():
            errors.append(f"{relative}: path is forbidden")
    return errors


def main() -> int:
    return report("forbidden_paths", collect_errors())


if __name__ == "__main__":
    raise SystemExit(main())
