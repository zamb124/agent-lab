"""Миграции Oxyde: диф зарегистрированных моделей против ``migrations/<db>/``.

Таблицы ищутся по ``Meta.is_table = True`` в ``core/`` и ``apps/``. База строки —
``__database_alias__`` или ``__database_aliases__``. Пустой каталог получает
``0001_initial``; непустой — следующий ``NNNN_<name>.py`` по дифу.
"""

from __future__ import annotations

import ast
import asyncio
import importlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from _oxyde_core import migration_compute_diff
from asyncpg.exceptions import UndefinedTableError
from oxyde.migrations import (
    apply_migrations,
    extract_current_schema,
    generate_migration_file,
    replay_migrations,
)
from oxyde.models.registry import assert_no_pending_models, iter_tables

from core.config import get_settings
from core.config.loader import get_project_root
from core.db.advisory_lock import session_advisory_lock
from core.db.migration_manifest import load_migration_manifest, register_migration_services
from core.db.oxyde_runtime import init_oxyde_databases
from core.db.postgres_service_databases import (
    ensure_postgres_service_databases_async,
    open_postgres_connection,
)
from core.db.service_registry import (
    ServiceDBConfig,
    get_all_services,
    get_service_by_name,
)
from core.logging import get_logger
from core.models.platform_model import PlatformModel
from core.types import JsonObject, JsonValue, parse_json_object, parse_json_value

logger = get_logger(__name__)

_tables_loaded = False
_MIGRATION_LOCK_HELD = "Cannot acquire migration lock"
_MIGRATION_QUERY_TIMEOUT_SECONDS = 120.0
_MIGRATION_WAIT_ATTEMPTS = 90


def _declares_table(path: Path, source: str) -> bool:
    tree = ast.parse(source, filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or node.name != "Meta":
            continue
        for statement in node.body:
            value: ast.expr | None = None
            if isinstance(statement, ast.Assign):
                if any(isinstance(target, ast.Name) and target.id == "is_table" for target in statement.targets):
                    value = statement.value
            elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                if statement.target.id == "is_table":
                    value = statement.value
            if isinstance(value, ast.Constant) and value.value is True:
                return True
    return False


def _table_module_names() -> list[str]:
    root = get_project_root()
    names: list[str] = []
    for package in (root / "core", root / "apps"):
        for path in sorted(package.rglob("*.py")):
            if "__pycache__" in path.parts or "migrations" in path.parts:
                continue
            source = path.read_text(encoding="utf-8")
            if "is_table" not in source:
                continue
            if not _declares_table(path, source):
                continue
            relative = path.relative_to(root).with_suffix("")
            names.append(".".join(relative.parts))
    return names


def _load_tables() -> None:
    global _tables_loaded
    if _tables_loaded:
        return
    for module_name in _table_module_names():
        _ = importlib.import_module(module_name)
    assert_no_pending_models()
    _tables_loaded = True


def _model_aliases(model: type[PlatformModel]) -> tuple[str, ...]:
    aliases = model.__database_aliases__
    if aliases:
        return aliases
    alias = model.__database_alias__
    if alias is None:
        raise RuntimeError(f"{model.__name__} has no __database_alias__")
    return (alias,)


def _table_name(model: type[PlatformModel]) -> str:
    return model.table_name()


def _tables_for_alias(alias: str) -> set[str]:
    names: set[str] = set()
    for model in iter_tables():
        if not issubclass(model, PlatformModel):
            raise RuntimeError(f"{model.__name__} is not a PlatformModel")
        if alias not in _model_aliases(model):
            continue
        names.add(_table_name(model))
    if not names:
        raise RuntimeError(f"database {alias} has no tables")
    return names


def _assert_aliases_registered() -> None:
    registered = {service.name for service in get_all_services()}
    for model in iter_tables():
        if not issubclass(model, PlatformModel):
            raise RuntimeError(f"{model.__name__} is not a PlatformModel")
        for alias in _model_aliases(model):
            if alias not in registered:
                raise RuntimeError(f"{model.__name__} uses unknown database alias {alias}")


def _json_object_from_schema(schema: JsonValue, field_name: str) -> JsonObject:
    return parse_json_object(json.dumps(schema), field_name)


def _schema_json(table_names: set[str]) -> str:
    parsed = _json_object_from_schema(extract_current_schema(dialect="postgres"), "oxyde schema")
    tables = parsed.get("tables")
    if not isinstance(tables, dict):
        raise RuntimeError("oxyde schema tables is not an object")
    selected: dict[str, JsonValue] = {}
    for table_name in table_names:
        spec = tables.get(table_name)
        if not isinstance(spec, dict):
            raise RuntimeError(f"table {table_name} is missing from the oxyde schema")
        selected[table_name] = spec
    parsed["tables"] = selected
    return json.dumps(parsed)


def _replayed_schema_json(directory: Path) -> str:
    if not any(directory.glob("[0-9]*.py")):
        return json.dumps({"version": 1, "tables": {}})
    parsed = _json_object_from_schema(replay_migrations(str(directory)), "oxyde replay")
    return json.dumps(parsed)


def _diff_operations(replayed_schema: str, target_schema: str) -> list[JsonObject]:
    parsed = parse_json_value(migration_compute_diff(replayed_schema, target_schema), "oxyde diff")
    if not isinstance(parsed, list):
        raise RuntimeError("oxyde diff is not a list")
    operations: list[JsonObject] = []
    for item in parsed:
        if not isinstance(item, dict):
            raise RuntimeError("oxyde diff operation is not an object")
        operations.append(item)
    return operations


def _postgres_database_name(db_url: str) -> str:
    name = db_url.split("?", 1)[0].rsplit("/", 1)[-1]
    if name == "":
        raise RuntimeError("database name is missing in the connection URL")
    return name


def _prepend_vector_extension(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    needle = "def upgrade(ctx):\n    \"\"\"Apply migration.\"\"\"\n"
    replacement = (
        "def upgrade(ctx):\n"
        "    \"\"\"Apply migration.\"\"\"\n"
        "    ctx.execute(\"CREATE EXTENSION IF NOT EXISTS vector\")\n"
    )
    if needle not in text:
        raise RuntimeError(f"{path}: upgrade() header was not found")
    _ = path.write_text(text.replace(needle, replacement, 1), encoding="utf-8")


def write_next_migration(
    operations: list[JsonObject],
    directory: Path,
    *,
    vector_database: bool,
) -> Path:
    """Пишет следующий файл цепочки. ``0001_initial`` получает ``CREATE EXTENSION vector``, следующий — нет."""
    existing = sorted(directory.glob("[0-9]*.py"))
    path = generate_migration_file(operations, directory, "initial" if not existing else None)
    if vector_database and not existing:
        _prepend_vector_extension(path)
    return path


def registered_migration_tables() -> dict[str, set[str]]:
    """Единый реестр для генератора и сверки схемы."""
    register_migration_services()
    _load_tables()
    _assert_aliases_registered()
    return {svc.name: _tables_for_alias(svc.name) for svc in get_all_services()}


def generate_migration_files(service: str | None = None) -> None:
    """Пишет миграцию по дифу моделей и уже лежащих файлов."""
    tables = registered_migration_tables()
    services = [get_service_by_name(service)] if service is not None else get_all_services()
    vector_databases = set(load_migration_manifest().postgres.vector_extensions)
    root = get_project_root()
    for svc in services:
        directory = root / svc.migrations_dir
        directory.mkdir(parents=True, exist_ok=True)
        operations = _diff_operations(
            _replayed_schema_json(directory),
            _schema_json(tables[svc.name]),
        )
        if not operations:
            logger.info("oxyde_migration_unchanged", service=svc.name)
            continue
        path = write_next_migration(
            operations,
            directory,
            vector_database=_postgres_database_name(svc.get_db_url()) in vector_databases,
        )
        logger.info("oxyde_migration_written", service=svc.name, path=str(path))


def migration_stems(directory: Path) -> list[str]:
    return sorted(path.stem for path in directory.glob("[0-9]*.py"))


async def applied_migration_names(db_url: str) -> set[str] | None:
    connection = await open_postgres_connection(db_url, command_timeout=_MIGRATION_QUERY_TIMEOUT_SECONDS)
    try:
        try:
            rows = await connection.fetch("SELECT name FROM oxyde_migrations")
        except UndefinedTableError:
            return None
    finally:
        await connection.close()
    return {str(row["name"]) for row in rows}


async def _has_tables(db_url: str) -> bool:
    connection = await open_postgres_connection(db_url, command_timeout=_MIGRATION_QUERY_TIMEOUT_SECONDS)
    try:
        count = await connection.fetchval(
            """
            SELECT COUNT(*)::int FROM information_schema.tables t
            WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'
            AND t.table_name <> 'oxyde_migrations'
            AND NOT EXISTS (
                SELECT 1 FROM pg_depend d
                JOIN pg_extension e ON e.oid = d.refobjid
                JOIN pg_class c ON c.oid = d.objid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE c.relname = t.table_name AND n.nspname = t.table_schema
                  AND d.classid = 'pg_class'::regclass
                  AND d.refclassid = 'pg_extension'::regclass
            )
            """,
        )
    finally:
        await connection.close()
    if isinstance(count, bool) or not isinstance(count, int):
        raise RuntimeError(f"table count is {count!r}")
    return count > 0


async def apply_service_migrations(
    service: ServiceDBConfig,
    db_url: str,
    directory: str,
    *,
    wait_attempts: int = _MIGRATION_WAIT_ATTEMPTS,
) -> None:
    """Накатывает файлы, которых нет в ``oxyde_migrations``. Пока другой процесс держит lock, ждёт."""
    stems = migration_stems(Path(directory))
    for _attempt in range(wait_attempts):
        applied = await applied_migration_names(db_url)
        if applied is not None and set(stems).issubset(applied):
            logger.info("oxyde_migrations_already_applied", service=service.name)
            return
        initial_recorded = applied is not None and "0001_initial" in applied
        if not initial_recorded and await _has_tables(db_url):
            await asyncio.sleep(2)
            continue
        try:
            applied_now = await apply_migrations(directory, db_alias=service.name)
        except RuntimeError as exc:
            if _MIGRATION_LOCK_HELD not in str(exc):
                raise
            await asyncio.sleep(2)
            continue
        logger.info("oxyde_migrations_applied", service=service.name, applied=applied_now)
        return
    applied = await applied_migration_names(db_url)
    if applied is not None and set(stems).issubset(applied):
        logger.info("oxyde_migrations_already_applied", service=service.name)
        return
    if (applied is None or "0001_initial" not in applied) and await _has_tables(db_url):
        raise RuntimeError(
            f"{service.name}: database already has tables and no oxyde migration 0001_initial. Drop the database and run upgrade again.",
        )
    raise RuntimeError(f"{service.name}: migration lock was not released")


async def run_migrations_async(service: str | None = None) -> None:
    """Применяет неприменённые файлы. База со старыми таблицами и без ``0001_initial`` — ошибка."""
    register_migration_services()
    settings = get_settings()
    shared_url = settings.database.shared_url
    if shared_url is None or shared_url == "":
        raise ValueError("database.shared_url is not set")
    # The shared database may not exist yet. Serialize bootstrap and schema changes on
    # the maintenance database before opening any pools, including for single-service runs.
    admin_url = urlsplit(shared_url)._replace(path="/postgres").geturl()
    async with session_advisory_lock(admin_url, "platform-migrations", wait_timeout=1800):
        await ensure_postgres_service_databases_async(reference_shared_url=shared_url)
        await init_oxyde_databases(default_url=shared_url, shared_url=shared_url, all_aliases=True)
        root = get_project_root()
        # Oxyde commits DDL before writing the receipt. A failing sibling must never
        # cancel a migration between those two operations.
        services = [get_service_by_name(service)] if service is not None else get_all_services()
        for svc in services:
            await apply_service_migrations(svc, svc.get_db_url(), str(root / svc.migrations_dir))
