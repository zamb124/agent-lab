"""Цепочка миграций: следующий файл, накат только неприменённых, отказ грязной базе, гейт номеров."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from shutil import copyfile
from typing import Protocol, runtime_checkable
from urllib.parse import urlparse, urlunparse

import pytest
import pytest_asyncio
from asyncpg import Connection
from oxyde import PoolSettings
from oxyde.db.pool import AsyncDatabase
from oxyde.migrations import rollback_migrations

from core.config import get_settings
from core.db.migrations import apply_service_migrations, write_next_migration
from core.db.postgres_service_databases import open_postgres_connection
from core.db.service_registry import ServiceDBConfig
from core.types import JsonObject
from scripts.gates.backend.migration_files import migration_chain_errors

_COMMAND_TIMEOUT_SECONDS = 120.0
_CREATE_TABLE: JsonObject = {
    "type": "create_table",
    "table": {
        "name": "probe",
        "fields": [{"name": "probe_id", "type": "varchar", "primary_key": True, "nullable": False}],
    },
}
_ADD_COLUMN: JsonObject = {
    "type": "add_column",
    "table": "probe",
    "field": {"name": "extra", "type": "varchar", "nullable": True},
}

_INITIAL = """\
depends_on = None


def upgrade(ctx):
    ctx.execute("CREATE TABLE chain_probe (probe_id text PRIMARY KEY, label text NOT NULL)")
    ctx.execute("INSERT INTO chain_probe (probe_id, label) VALUES ('seed', 'initial')")


def downgrade(ctx):
    ctx.execute("DROP TABLE chain_probe")
"""

_SECOND = """\
depends_on = "0001_initial"


def upgrade(ctx):
    ctx.execute("ALTER TABLE chain_probe ADD COLUMN extra text")
    ctx.execute("UPDATE chain_probe SET extra = 'second' WHERE probe_id = 'seed'")


def downgrade(ctx):
    ctx.execute("ALTER TABLE chain_probe DROP COLUMN extra")
"""


def _url_for_database(base_url: str, database: str) -> str:
    parsed = urlparse(base_url)
    return urlunparse(parsed._replace(path=f"/{database}"))


@dataclass(frozen=True)
class ChainDatabase:
    name: str
    url: str
    service: ServiceDBConfig
    pool: AsyncDatabase


@pytest_asyncio.fixture
async def chain_database(unique_id: str) -> AsyncIterator[ChainDatabase]:
    """Пустая база Postgres и пул Oxyde с отдельным алиасом. После теста база удаляется."""
    name = f"mig{unique_id}"
    if not name.isidentifier():
        raise RuntimeError(f"database name {name} is not an identifier")
    settings = get_settings()
    shared_url = settings.database.shared_url
    if shared_url is None or shared_url == "":
        raise RuntimeError("database.shared_url is not set")
    admin = await open_postgres_connection(shared_url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await admin.execute(f"CREATE DATABASE {name}")
    finally:
        await admin.close()
    url = _url_for_database(shared_url, name)
    pool = AsyncDatabase(
        url,
        name=name,
        settings=PoolSettings(
            # Advisory lock держит одно соединение, SQL миграции — второе.
            max_connections=2,
            acquire_timeout=settings.database.pool_acquire_timeout_seconds,
        ),
        auto_register=True,
        overwrite=True,
    )
    await pool.connect()
    service = ServiceDBConfig(
        name=name,
        get_db_url=lambda: url,
        models_module="core.db.migrations",
        migrations_dir=f"migrations/{name}",
    )
    try:
        yield ChainDatabase(name=name, url=url, service=service, pool=pool)
    finally:
        await pool.disconnect()
        admin = await open_postgres_connection(shared_url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
        try:
            _ = await admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = $1 AND pid <> pg_backend_pid()",
                name,
            )
            _ = await admin.execute(f"DROP DATABASE {name}")
        finally:
            await admin.close()


def test_write_next_migration_appends_file_and_keeps_initial(tmp_path: Path) -> None:
    """Второй вызов дописывает 0002 и не меняет байты 0001. vector — только в 0001."""
    directory = tmp_path / "svc"
    directory.mkdir()

    first = write_next_migration([_CREATE_TABLE], directory, vector_database=True)
    initial_bytes = first.read_bytes()

    second = write_next_migration([_ADD_COLUMN], directory, vector_database=True)

    assert first.name == "0001_initial.py"
    assert second.name == "0002_add_extra_to_probe.py"
    assert first.read_bytes() == initial_bytes
    assert 'ctx.execute("CREATE EXTENSION IF NOT EXISTS vector")' in first.read_text(encoding="utf-8")
    assert "vector" not in second.read_text(encoding="utf-8")
    assert sorted(path.name for path in directory.glob("[0-9]*.py")) == [
        "0001_initial.py",
        "0002_add_extra_to_probe.py",
    ]


def test_migration_chain_errors_reject_gaps_and_foreign_files(tmp_path: Path) -> None:
    """Гейт принимает сплошную цепочку и отвергает дыру, чужой файл и каталог без 0001."""
    root = tmp_path
    valid = root / "valid"
    valid.mkdir()
    _ = (valid / "0001_initial.py").write_text("", encoding="utf-8")
    _ = (valid / "0002_add_extra.py").write_text("", encoding="utf-8")
    broken = root / "broken"
    broken.mkdir()
    _ = (broken / "0001_initial.py").write_text("", encoding="utf-8")
    _ = (broken / "0003_skipped.py").write_text("", encoding="utf-8")
    _ = (broken / "notes.txt").write_text("", encoding="utf-8")
    empty = root / "empty"
    empty.mkdir()

    assert migration_chain_errors(valid, root=root) == []
    assert migration_chain_errors(broken, root=root) == [
        "broken/notes.txt: migration file must be NNNN_<name>.py",
        "broken: migration numbers must be 0001..0002 without gaps",
    ]
    assert migration_chain_errors(empty, root=root) == ["empty/0001_initial.py: missing"]


@pytest.mark.asyncio
async def test_upgrade_applies_only_pending_files(chain_database: ChainDatabase, tmp_path: Path) -> None:
    """0001 пишет одну строку. 0002 добавляет колонку. Повтор не дублирует строку и не теряет 0001."""
    directory = tmp_path / "migrations"
    directory.mkdir()
    _ = (directory / "0001_initial.py").write_text(_INITIAL, encoding="utf-8")

    await apply_service_migrations(chain_database.service, chain_database.url, str(directory))
    _ = (directory / "0002_add_extra.py").write_text(_SECOND, encoding="utf-8")
    await apply_service_migrations(chain_database.service, chain_database.url, str(directory))
    await apply_service_migrations(chain_database.service, chain_database.url, str(directory))

    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        rows = await connection.fetch("SELECT probe_id, label, extra FROM chain_probe ORDER BY probe_id")
        applied = await connection.fetch("SELECT name FROM oxyde_migrations ORDER BY name")
    finally:
        await connection.close()

    assert [(row["probe_id"], row["label"], row["extra"]) for row in rows] == [("seed", "initial", "second")]
    assert [row["name"] for row in applied] == ["0001_initial", "0002_add_extra"]


@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.asyncio
async def test_worktracker_author_index_roundtrip(chain_database: ChainDatabase, tmp_path: Path) -> None:
    """Переход 0005 → 0006 → 0005 сохраняет задачи и настроенную очередь."""
    source = Path("migrations/worktracker")
    for number in range(1, 6):
        (file,) = source.glob(f"{number:04d}_*.py")
        _ = copyfile(file, tmp_path / file.name)
    database = chain_database
    await apply_service_migrations(database.service, database.url, str(tmp_path))
    connection = await open_postgres_connection(database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute(
            """
            INSERT INTO work_queues
                (work_queue_id, company_id, name, work_queue_slug, owner_user_id, created_at, updated_at)
            VALUES ('q1', 'company', 'Доставка', 'delivery', 'user1', now(), now());
            INSERT INTO work_items
                (work_item_id, company_id, title, created_by, created_at, updated_at,
                 labels, assignment, hooks, links, variables, attachments)
            VALUES ('wi1', 'company', 'Посылка', '{"actor_kind":"user","user_id":"user1"}', now(), now(),
                    '[]', '{"assignee_kind":"unassigned"}', '[]', '[]', '{}', '[]');
            """
        )
        snapshot = """
            SELECT (SELECT jsonb_agg(q) FROM work_queues q) AS queues,
                   (SELECT jsonb_agg(w) FROM work_items w) AS items
        """
        indexes = """
            SELECT indexname FROM pg_indexes
            WHERE schemaname = 'public' AND tablename = 'work_items' AND indexdef LIKE '%created_by%'
        """
        before = await connection.fetch(snapshot)
        previous_indexes = await connection.fetch(indexes)
        assert [row["indexname"] for row in previous_indexes] == ["work_items_created_by_idx"]
        migration = "0006_work_item_author_page.py"
        _ = copyfile(source / migration, tmp_path / migration)
        await apply_service_migrations(database.service, database.url, str(tmp_path))
        assert await connection.fetch(snapshot) == before
        assert [row["indexname"] for row in await connection.fetch(indexes)] == [
            "work_items_company_id_created_by_created_at_work_item_id_idx"
        ]
        assert await rollback_migrations(migrations_dir=str(tmp_path), db_alias=database.service.name) == [
            Path(migration).stem
        ]
        assert await connection.fetch(snapshot) == before
        assert await connection.fetch(indexes) == previous_indexes
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_upgrade_rejects_database_with_tables_and_without_initial(
    chain_database: ChainDatabase,
    tmp_path: Path,
) -> None:
    """Таблицы без записи 0001_initial не накатываются, чужая таблица остаётся."""
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("CREATE TABLE leftover (leftover_id text PRIMARY KEY)")
    finally:
        await connection.close()
    directory = tmp_path / "migrations"
    directory.mkdir()
    _ = (directory / "0001_initial.py").write_text(_INITIAL, encoding="utf-8")

    with pytest.raises(RuntimeError, match="no oxyde migration 0001_initial"):
        await apply_service_migrations(
            chain_database.service,
            chain_database.url,
            str(directory),
            wait_attempts=1,
        )

    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        leftover = await connection.fetchval(
            "SELECT to_regclass('public.leftover')::text",
        )
        probe = await connection.fetchval("SELECT to_regclass('public.chain_probe')::text")
    finally:
        await connection.close()
    assert leftover == "leftover"
    assert probe is None


@pytest.mark.asyncio
async def test_unified_file_reader_upgrades_saved_graphs(
    chain_database: ChainDatabase, tmp_path: Path,
) -> None:
    directory = tmp_path / "migrations"
    directory.mkdir()
    _ = (directory / "0001_initial.py").write_text(_INITIAL, encoding="utf-8")
    await apply_service_migrations(chain_database.service, chain_database.url, str(directory))
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE TABLE nodes(tools jsonb);
            CREATE TABLE agent_skills(tool_refs jsonb);
            CREATE TABLE flows(nodes json, branches json);
            INSERT INTO nodes VALUES ('["documents_read","keep","read_file"]');
            INSERT INTO agent_skills VALUES ('[{"tool_id":"documents_read","tool_row_id":"1:x:documents_read","parameters_schema":{}}]');
            INSERT INTO flows VALUES (
                '{"a":{"tools":["documents_read"],"prompt":"documents_read"},"b":{"tools":[{"tool_id":"documents_read","code":"custom"}]}}',
                '{"main":{"nodes":{"n":{"tools":[{"tool_id":"documents_read"}]}}},"other":{"title":"keep"}}'
            );
        """)
        migration = Path("migrations/flows/0023_unify_file_reader.py").read_text(encoding="utf-8")
        _ = (directory / "0002_file_reader.py").write_text(
            migration.replace("0022_project_settings", "0001_initial"), encoding="utf-8"
        )
        await apply_service_migrations(chain_database.service, chain_database.url, str(directory))
        result = await connection.fetch("""
            SELECT
                tools = '["keep","read_file"]'::jsonb AS unique_tools,
                tool_refs = '[{"tool_id":"read_file","tool_row_id":"1:x:read_file"}]'::jsonb AS skill,
                nodes #>> '{a,tools,0}' AS tool,
                nodes #>> '{a,prompt}' AS prompt,
                nodes #>> '{b,tools,0,tool_id}' AS custom,
                branches #>> '{main,nodes,n,tools,0,tool_id}' AS branch,
                branches #>> '{other,title}' AS other
            FROM nodes, agent_skills, flows
        """)
        row = result[0]
        assert row["unique_tools"] and row["skill"]
        assert row["tool"] == row["branch"] == "read_file"
        assert row["prompt"] == row["custom"] == "documents_read"
        assert row["other"] == "keep"
    finally:
        await connection.close()


class _Statements:
    def __init__(self) -> None:
        self.sql: list[str] = []

    def execute(self, sql: str) -> None:
        self.sql.append(sql)


@runtime_checkable
class _SqlMigration(Protocol):
    def upgrade(self, statements: _Statements) -> None: ...
    def downgrade(self, statements: _Statements) -> None: ...


def _migration(path: str) -> _SqlMigration:
    module = import_module(path)
    if not isinstance(module, _SqlMigration):
        raise TypeError(f"Both directions are required for {path}")
    return module


async def _apply_sql(connection: Connection, direction: Callable[[_Statements], None]) -> None:
    statements = _Statements()
    direction(statements)
    for sql in statements.sql:
        _ = await connection.execute(sql)


@pytest.mark.asyncio
async def test_project_branch_identity_and_rollback_guard(chain_database: ChainDatabase) -> None:
    from asyncpg.exceptions import RaiseError

    from core.sandbox.guest.models import sandbox_guest_id

    migration = _migration("migrations.shared.0024_project_branch")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)

    try:
        _ = await connection.execute("""
            CREATE TABLE sandbox_guests (
                sandbox_guest_id text PRIMARY KEY, company_id text, flow_id text, node_id text,
                catalog_id text, image_digest text
            );
            INSERT INTO sandbox_guests VALUES ('заказ:🧭', 'company', 'заказ', '🧭', 'test', 'sha256:value');
        """)
        await _apply_sql(connection, migration.upgrade)
        rows = await connection.fetch("SELECT * FROM sandbox_guests")
        assert len(rows) == 1
        assert rows[0]["branch_id"] == "default"
        assert rows[0]["sandbox_guest_id"] == sandbox_guest_id("company", "заказ", "default", "🧭")
        assert rows[0]["catalog_id"] == "test" and rows[0]["image_digest"] == "sha256:value"
        _ = await connection.execute("UPDATE sandbox_guests SET branch_id = 'review'")
        with pytest.raises(RaiseError, match="Cannot collapse branch-specific project publications"):
            await _apply_sql(connection, migration.downgrade)
        _ = await connection.execute("UPDATE sandbox_guests SET branch_id = 'default'")
        await _apply_sql(connection, migration.downgrade)
        rows = await connection.fetch("SELECT * FROM sandbox_guests")
        assert rows[0]["sandbox_guest_id"] == "заказ:🧭"
        assert "branch_id" not in rows[0]
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_revision_catalog_check_and_rollback_guard(chain_database: ChainDatabase) -> None:
    from asyncpg.exceptions import CheckViolationError

    migration = _migration("migrations.shared.0025_document_revision")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE TABLE files (
                source_kind text NOT NULL, catalog_id text,
                CONSTRAINT files_catalog_required_chk CHECK (catalog_id IS NOT NULL)
            );
            INSERT INTO files VALUES ('office_document', 'catalog');
        """)
        await _apply_sql(connection, _migration("migrations.shared.0010_stock_entity_files_catalog").upgrade)
        await _apply_sql(connection, migration.upgrade)
        _ = await connection.execute("INSERT INTO files VALUES ('document_revision', NULL), ('stock_entity', NULL)")
        with pytest.raises(CheckViolationError):
            _ = await connection.execute("INSERT INTO files VALUES ('document_revision', 'catalog')")
        with pytest.raises(CheckViolationError):
            await _apply_sql(connection, migration.downgrade)
        with pytest.raises(CheckViolationError):
            _ = await connection.execute("INSERT INTO files VALUES ('office_document', NULL)")
        _ = await connection.execute("DELETE FROM files WHERE source_kind = 'document_revision'")
        await _apply_sql(connection, migration.downgrade)
        with pytest.raises(CheckViolationError):
            _ = await connection.execute("INSERT INTO files VALUES ('document_revision', NULL)")
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_rag_status_migration_preserves_attempts_and_prevents_loss(chain_database: ChainDatabase) -> None:
    from asyncpg.exceptions import UniqueViolationError

    migration = _migration("migrations.rag.0003_namespace_document_status")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE TABLE document_processing_status (
                document_id varchar(255) PRIMARY KEY, namespace_id varchar(255) NOT NULL,
                task_id varchar(255) NOT NULL UNIQUE, s3_key varchar(1000), s3_bucket varchar(255)
            );
            INSERT INTO document_processing_status VALUES ('file', 'catalog', 'first', 'old', 'storage');
        """)
        await _apply_sql(connection, migration.upgrade)
        insert = """
            INSERT INTO document_processing_status (document_processing_status_id, document_id, namespace_id, task_id)
            VALUES ('second-id', 'file', $1, 'second')
        """
        with pytest.raises(UniqueViolationError):
            _ = await connection.execute(insert, "catalog")
        _ = await connection.execute(insert, "memory")
        with pytest.raises(UniqueViolationError):
            await _apply_sql(connection, migration.downgrade)
        rows = await connection.fetch("SELECT * FROM document_processing_status ORDER BY task_id")
        assert [row["task_id"] for row in rows] == ["first", "second"]
        status_id = rows[0]["document_processing_status_id"]
        assert isinstance(status_id, str) and len(status_id) == 32
        assert "s3_key" not in rows[0] and "s3_bucket" not in rows[0]
        _ = await connection.execute("DELETE FROM document_processing_status WHERE task_id='second'")
        await _apply_sql(connection, migration.downgrade)
        rows = await connection.fetch("SELECT * FROM document_processing_status")
        assert len(rows) == 1 and rows[0]["task_id"] == "first"
        assert "document_processing_status_id" not in rows[0]
    finally:
        await connection.close()


@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.asyncio
async def test_router_reservation_survives_network_migration(chain_database: ChainDatabase, tmp_path: Path) -> None:
    """Build the shared schema from scratch, then upgrade a live reservation without inventing its route."""
    source = Path("migrations/shared")
    for number in range(1, 34):
        (file,) = source.glob(f"{number:04d}_*.py")
        _ = copyfile(file, tmp_path / file.name)
    database = chain_database
    await apply_service_migrations(database.service, database.url, str(tmp_path))
    connection = await open_postgres_connection(database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute(
            """
            INSERT INTO router_operations (
                operation_id, company_id, project_id, user_id, principal_id, connection_revision,
                request_digest, scope_digest, endpoint, model_id, cost_origin, state,
                reservation_id, held_rub, created_at, updated_at
            ) VALUES (
                'op1', 'co', 'pr', 'us', 'key', 'rev', 'digest', 'scope', 'chat/completions',
                'model', 'platform', 'admitted', 'res', 0.000001, now(), now()
            )
            """
        )
        _ = await connection.execute(
            """
            INSERT INTO api_keys (
                key_id, company_id, name, key_hash, key_prefix, scopes, created_by, revoked, created_at
            ) VALUES ('original', 'co', 'original', 'test-hash', 'hum_prefix', '["agents:read"]', 'us', false, now())
            """
        )
        for number in range(34, 38):
            (file,) = source.glob(f"{number:04d}_*.py")
            _ = copyfile(file, tmp_path / file.name)
        for _attempt in range(2):
            await apply_service_migrations(database.service, database.url, str(tmp_path))
        keys = await connection.fetch("SELECT key_hash, revoked, router_policy FROM api_keys WHERE key_id='original'")
        assert await connection.fetchval("SELECT count(*) FROM router_project_limits") == 0
        assert await connection.fetchval(
            "SELECT to_regclass('router_operations_company_id_project_id_created_at_idx') IS NOT NULL"
        )
        assert [(row["key_hash"], row["revoked"], row["router_policy"]) for row in keys] == [
            ("test-hash", False, None)
        ]
        rows = await connection.fetch(
            "SELECT reservation_id, held_rub::text AS held, network_path FROM router_operations"
        )
        assert [(row["reservation_id"], row["held"], row["network_path"]) for row in rows] == [
            ("res", "0.000001", None)
        ]
    finally:
        await connection.close()
