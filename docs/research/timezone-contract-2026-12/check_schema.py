"""Строгая сверка реестра Oxyde с локальным тестовым PostgreSQL. Только чтение."""

import argparse
import csv
import io
import subprocess
import sys
from pathlib import Path
from typing import TypedDict

from oxyde.migrations import extract_current_schema
from pydantic import TypeAdapter

from core.db.migration_manifest import load_migration_manifest
from core.db.migrations import registered_migration_tables


class ColumnType(TypedDict):
    kind: str


class SchemaField(TypedDict):
    name: str
    column_type: ColumnType


class Table(TypedDict):
    fields: list[SchemaField]


# Создаётся прямым SQL в migrations/flows/0018_chat_project_lifecycle.py.
SQL_OWNED = {("platform_agents", "chat_project_moves", "moved_at")}
QUERY = Path(__file__).with_name("inventory.sql").read_text(encoding="utf-8")


def inspect_database(database: str) -> list[dict[str, str]]:
    output = subprocess.check_output(
        [
            "docker",
            "exec",
            "-i",
            "agentlab_postgres_test",
            "sh",
            "-c",
            'exec psql -Xq --csv -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"',
            "sh",
            database,
        ],
        input=QUERY,
        text=True,
    )
    rows = list(csv.DictReader(io.StringIO(output)))
    if not rows or any(row["database_name"] != database for row in rows):
        raise ValueError(f"Нет подтверждённой схемы {database}")
    return rows


def verify_schema(actual: dict[tuple[str, str, str], str]) -> int:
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
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("--inventory", action="store_true", help="Сверить переданную по stdin схему изолированных баз")
    if parser.parse_args().inventory:
        schema = {(db, table, column): kind for db, table, column, kind in csv.reader(sys.stdin)}
    else:
        schema = {
            (db, row["table_name"], row["column_name"]): row["sql_type"]
            for db in sorted(set(load_migration_manifest().postgres.databases) - {"openfga"})
            for row in inspect_database(db)
        }
    raise SystemExit(verify_schema(schema))
