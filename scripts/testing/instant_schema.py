"""Строгая сверка реестра Oxyde с локальным тестовым PostgreSQL. Только чтение."""

import asyncio
import os
from pathlib import Path
from typing import TypedDict

from oxyde.migrations import extract_current_schema
from pydantic import TypeAdapter

from core.db.migration_manifest import load_migration_manifest
from core.db.migrations import registered_migration_tables
from core.db.parallel import across_databases
from core.db.postgres_service_databases import open_postgres_connection
from core.db.service_registry import get_unique_db_urls


class ColumnType(TypedDict):
    kind: str


class SchemaField(TypedDict):
    name: str
    column_type: ColumnType


class Table(TypedDict):
    fields: list[SchemaField]


# Tables maintained by SQL in flows/0018_chat_project_lifecycle and shared/0075_router_catalog.
SQL_OWNED = {
    ("platform_agents", "chat_project_moves", "moved_at"),
    ("platform_shared", "router_catalogs", "valid_until"),
}
QUERY = Path(__file__).with_name("instant_columns.sql").read_text(encoding="utf-8")
type Inventory = dict[tuple[str, str, str], str]


async def check_databases() -> int:
    """Сверить фактические типы до первого запуска сервисов, даже если цепочка уже применена."""
    actual: Inventory = {}

    async def read(url: str) -> None:
        connection = await open_postgres_connection(url, command_timeout=30)
        try:
            for row in await connection.fetch(QUERY):
                key = (str(row["database_name"]), str(row["table_name"]), str(row["column_name"]))
                if key in actual:
                    raise ValueError(f"Duplicate database column: {key}")
                actual[key] = str(row["sql_type"])
        finally:
            await connection.close()

    _ = await across_databases(get_unique_db_urls(), read)
    return verify_schema(actual)


def verify_schema(actual: Inventory) -> int:
    registry = registered_migration_tables()
    tables = TypeAdapter(dict[str, Table]).validate_python(
        extract_current_schema(dialect="postgres")["tables"]
    )
    manifest = load_migration_manifest()
    databases = set(manifest.postgres.databases) - {"openfga"}
    aliases = {
        ("platform_agents" if s.name == "flows" else f"platform_{s.name}"): s.name
        for s in manifest.services
    }
    if databases != set(aliases) or len(aliases) != len(manifest.services):
        raise ValueError("Проверьте соответствие сервисов и баз в манифесте")
    models: dict[tuple[str, str, str], str] = {}
    for db, alias in sorted(aliases.items()):
        for table in registry[alias]:
            for field in tables[table]["fields"]:
                kind = field["column_type"]["kind"]
                if kind in {"date_time", "date_time_utc"}:
                    models[db, table, field["name"]] = kind
    errors = 0
    for key in sorted(actual.keys() | models.keys() | SQL_OWNED):
        expected = None if key in SQL_OWNED else "date_time_utc"
        if actual.get(key) != "timestamp with time zone" or models.get(key) != expected:
            print(".".join(key), actual.get(key), models.get(key))
            errors += 1
    print(
        f"databases={len(databases)} columns={len(actual)} models={len(models)} ",
        f"naive_db={sum(v == 'timestamp without time zone' for v in actual.values())} ",
        f"naive_models={sum(v == 'date_time' for v in models.values())} ",
        f"only_model={len(models.keys() - actual.keys())} only_sql={len(actual.keys() - models.keys())} ",
        f"errors={errors}",
        sep="",
    )
    return int(errors > 0)


if __name__ == "__main__":
    from core.db.migration_manifest import bootstrap_migration_registry
    from tests.fixtures.test_database_env import TEST_DATABASE_ENV

    for key, value in TEST_DATABASE_ENV.items():
        _ = os.environ.setdefault(key, value)

    bootstrap_migration_registry()
    raise SystemExit(asyncio.run(check_databases()))
