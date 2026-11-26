"""Проверки гейта scripts/gates/backend/forbidden_paths.py."""

from __future__ import annotations

from pathlib import Path

from scripts.gates.backend.forbidden_paths import collect_errors


def _touch(root: Path, relative: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text("", encoding="utf-8")


def test_forbidden_files_repositories_and_service_db_dirs(tmp_path: Path) -> None:
    """Контейнер DI, query-модуль, репозиторий и каталог db любого сервиса — нарушения."""
    _touch(tmp_path, "apps/shop/components.py")
    _touch(tmp_path, "core/identity/container.py")
    _touch(tmp_path, "apps/stock/services/stock_queries.py")
    _touch(tmp_path, "apps/wiki/db/repositories/page.py")
    _touch(tmp_path, "apps/flows/src/db/seed_lock.py")
    _touch(tmp_path, "core/db/advisory_lock.py")
    errors = collect_errors(tmp_path)
    assert errors == [
        "apps/shop/components.py: recipes живут в di.py процесса",
        "apps/stock/services/stock_queries.py: второй объект композиции и query-модуль запрещены",
        "apps/wiki/db/repositories: запросы — @classmethod модели, не репозиторий",
        "core/identity/container.py: второй объект композиции и query-модуль запрещены",
        "apps/flows/src/db: каталог db сервиса запрещён — таблицы в models/, DB-примитивы в core/db",
        "apps/wiki/db: каталог db сервиса запрещён — таблицы в models/, DB-примитивы в core/db",
    ]
