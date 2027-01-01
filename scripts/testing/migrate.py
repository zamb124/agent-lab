"""
Накат цепочки миграций на тестовые базы.

Вызывается из ``make test-up`` до старта стека. pytest миграции не применяет:
``setup_database_before_tests`` только проверяет, что каждый файл цепочки
есть в ``oxyde_migrations``.

База со старыми таблицами и без записи ``0001_initial`` не накатывается: её
удаляют и поднимают пустой. Сид компании ``system`` нужен до старта сервисов.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from tests.fixtures.test_database_env import (
    TEST_DATABASE_ENV,
    TEST_IDENTITY_PASSWORD,
    TEST_IDENTITY_ROLE,
)

for _env_key, _env_value in TEST_DATABASE_ENV.items():
    _ = os.environ.setdefault(_env_key, _env_value)
_ = os.environ.setdefault("TESTING", "true")


async def _seed_system_company() -> None:
    from core.identity.system_bootstrap import ensure_system_company_exists

    _ = await ensure_system_company_exists()


async def _install_identity_reader() -> None:
    """Only the fixed loopback test database. Never consume a shell DSN or production role."""
    from core.db.postgres_service_databases import open_postgres_connection

    owner = await open_postgres_connection(TEST_DATABASE_ENV["DATABASE__SHARED_URL"], command_timeout=8)
    try:
        if not await owner.fetchval("SELECT EXISTS (SELECT FROM pg_roles WHERE rolname=$1)", TEST_IDENTITY_ROLE):
            _ = await owner.execute(f"CREATE ROLE {TEST_IDENTITY_ROLE} LOGIN PASSWORD '{TEST_IDENTITY_PASSWORD}'")
        grants = Path("deploy/scripts/router_identity.sql").read_text().split("BEGIN;", 1)[1]
        _ = await owner.execute("BEGIN;" + grants.replace(':"identity_role"', TEST_IDENTITY_ROLE))
    finally:
        await owner.close()


async def _run() -> int:
    from core.db.migration_manifest import bootstrap_migration_registry
    from core.db.migrations import run_migrations_async
    from scripts.testing.instant_schema import check_databases

    bootstrap_migration_registry()
    await run_migrations_async()
    if await check_databases():
        raise RuntimeError("test_migrate: timestamp schema differs from the registered models")
    await _install_identity_reader()
    await _seed_system_company()
    print("test_migrate: цепочка миграций применена, компания system есть")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_run()))
