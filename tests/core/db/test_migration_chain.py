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
    dialect: str = "postgres"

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


@pytest.mark.asyncio
async def test_inference_identity_conflict_and_rollback(chain_database: ChainDatabase) -> None:
    from asyncpg.exceptions import UniqueViolationError

    migration = _migration("migrations.shared.0048_inference_model_identity")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE TABLE inference_models (api_model_id TEXT UNIQUE, generation TEXT, status TEXT);
            INSERT INTO inference_models VALUES ('Rank', 'live', 'ready'), ('rank', 'retired', 'deleted');
        """)
        query = "SELECT api_model_id, generation, status FROM inference_models ORDER BY generation"
        before = await connection.fetch(query)
        with pytest.raises(UniqueViolationError):
            async with connection.transaction():
                await _apply_sql(connection, migration.upgrade)
        assert await connection.fetch(query) == before

        _ = await connection.execute("UPDATE inference_models SET api_model_id='reserved' WHERE generation='retired'")
        resolved = await connection.fetch(query)
        async with connection.transaction():
            await _apply_sql(connection, migration.upgrade)
        insert = "INSERT INTO inference_models VALUES ($1, 'candidate', 'pending')"
        for name in ("RANK", "Reserved"):
            with pytest.raises(UniqueViolationError):
                _ = await connection.execute(insert, name)
        assert await connection.fetch(query) == resolved
        await _apply_sql(connection, migration.downgrade)
        assert await connection.fetch(query) == resolved
        _ = await connection.execute(insert, "RANK")
        with pytest.raises(UniqueViolationError):
            _ = await connection.execute(insert, "Rank")
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_rag_index_space_preserves_known_vectors_and_isolates_unverified_sources(chain_database: ChainDatabase) -> None:
    from asyncpg.exceptions import CheckViolationError

    from core.models.embedding_space import EmbeddingSpace

    migration = _migration("migrations.rag.0007_index_versions")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE EXTENSION vector;
            CREATE TABLE vector_documents (
                id int PRIMARY KEY, embedding_model varchar(255), embedding vector(1024), metadata jsonb NOT NULL
            );
            CREATE INDEX vector_documents_embedding_model_idx ON vector_documents (embedding_model);
            INSERT INTO vector_documents VALUES
                (1, 'модель', array_fill(1.0::real, ARRAY[1024])::vector,
                 '{"indexing_runtime":{"embedding":{"model_used":"модель","provider":"inference","dimension":1024}}}'),
                (2, 'модель', array_fill(2.0::real, ARRAY[1024])::vector,
                 '{"indexing_runtime":{"embedding":{"model_used":"модель","provider":"inference",
                    "dimension":1024,"mrl_output_dimension":512}}}'),
                (3, 'модель', array_fill(3.0::real, ARRAY[1024])::vector, '{}'),
                (4, 'модель', array_fill(4.0::real, ARRAY[1024])::vector,
                 '{"indexing_runtime":{"embedding":{"model_used":"другая","provider":"inference","dimension":1024}}}'),
                (5, NULL, NULL, '{}');
        """)
        await _apply_sql(connection, migration.upgrade)
        rows = await connection.fetch("""
            SELECT embedding_space, (embedding::real[])[1] AS first, alternate_embedding_space
            FROM vector_documents ORDER BY id
        """)
        space = EmbeddingSpace(provider="inference", model="модель", dimension=1024)
        prefix = space.model_copy(update={"mrl_output_dimension": 512})
        assert [row["first"] for row in rows] == [1.0, 2.0, 3.0, 4.0, None]
        assert rows[0]["embedding_space"] == space.space_id
        assert rows[1]["embedding_space"] == prefix.space_id != space.space_id
        assert all(row["embedding_space"] not in {space.space_id, prefix.space_id} for row in rows[2:])
        assert all(row["alternate_embedding_space"] is None for row in rows)
        with pytest.raises(CheckViolationError):
            _ = await connection.execute("UPDATE vector_documents SET alternate_embedding = embedding WHERE id = 1")
        with pytest.raises(RuntimeError, match="verified snapshot"):
            await _apply_sql(connection, migration.downgrade)
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_only_system_duplicate_index_schedule_is_cancelled(chain_database: ChainDatabase) -> None:
    migration = _migration("migrations.shared.0049_rag_index_schedule")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE TABLE scheduler_tasks (
                id int PRIMARY KEY, company_id text DEFAULT 'system', created_by_user_id text,
                schedule_id text DEFAULT 'redis', next_run_at timestamptz DEFAULT now(), updated_at timestamptz,
                task_name text DEFAULT 'networkle_reembed_stale_documents_tick', target_service text DEFAULT 'networkle',
                schedule_type text DEFAULT 'cron', status text DEFAULT 'pending'
            );
            INSERT INTO scheduler_tasks (id) SELECT generate_series(1, 7);
            UPDATE scheduler_tasks SET status = 'paused' WHERE id = 2;
            UPDATE scheduler_tasks SET company_id = 'company' WHERE id = 3;
            UPDATE scheduler_tasks SET created_by_user_id = 'owner' WHERE id = 4;
            UPDATE scheduler_tasks SET task_name = 'rag_reembed_stale_documents_tick', target_service = 'rag' WHERE id = 5;
            UPDATE scheduler_tasks SET status = 'executed' WHERE id = 6;
            UPDATE scheduler_tasks SET schedule_type = 'one_time' WHERE id = 7;
        """)
        await _apply_sql(connection, migration.upgrade)
        await _apply_sql(connection, migration.upgrade)
        rows = await connection.fetch("SELECT * FROM scheduler_tasks ORDER BY id")
        assert [row["status"] for row in rows] == [
            "cancelled", "cancelled", "pending", "pending", "pending", "executed", "pending",
        ]
        assert all(row["schedule_id"] is None and row["next_run_at"] is None for row in rows[:2])
        assert all(row["schedule_id"] == "redis" and row["updated_at"] is None for row in rows[2:])
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_router_graph_transport_migration(chain_database: ChainDatabase) -> None:
    from asyncpg.exceptions import RaiseError

    migration = _migration("migrations.flows.0026_router_connections")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE TABLE resources(resource_row_id text PRIMARY KEY, company_id text, resource_id text, resource_type text, config jsonb);
            CREATE TABLE nodes(node_row_id text PRIMARY KEY, company_id text, llm jsonb, resources jsonb, tools jsonb);
            CREATE TABLE flows(flow_row_id text PRIMARY KEY, company_id text, nodes jsonb, resources jsonb, branches jsonb);
            CREATE TABLE tools(tool_row_id text PRIMARY KEY, company_id text, resources jsonb);
            CREATE TABLE agent_skills(agent_skill_row_id text PRIMARY KEY, company_id text, tool_refs jsonb);
            INSERT INTO resources VALUES
                ('a:r','a','r','llm','{"provider":"custom:one","model":"v:1","api_key":null}'),
                ('b:r','b','r','rag','{"api_key":"unrelated"}');
            INSERT INTO nodes VALUES ('n','a','{"base_url":null,"temperature":0.2}',
                '{"x":{"resource_id":"r","config":{"api_key":null,"seed":1}}}',NULL);
            INSERT INTO tools VALUES ('t','b','{"x":{"resource_id":"r","config":{"api_key":"keep"}}}');
            INSERT INTO agent_skills VALUES ('s','a','[{"resources":{"x":{"resource_type":"llm",
                "config":{"provider":"custom:one","model":"v:1","folder_id":null}}}}]');
            INSERT INTO flows VALUES ('old','a',
                '{"n":{"llm":{"provider":"linnex_llm","model":"free","api_key":null},"prompt":"unchanged"}}',
                '{"r":{"resource_type":"llm","config":{"provider":"openai","model":"m","base_url":null}}}',
                '{"main":{"nodes":{"step":{"llm":{"fallback_models":[
                    {"provider":"custom:one","model":"v:1","api_key":"do-not-print"},
                    {"provider":"custom:two","model":"v:2"}]}}}}}');
        """)
        with pytest.raises(RaiseError, match=r"branches.main.nodes.step.llm.fallback_models\[0\].api_key") as refusal:
            await _apply_sql(connection, migration.upgrade)
        assert "do-not-print" not in str(refusal.value)
        assert await connection.fetchval("SELECT config ? 'api_key' FROM resources WHERE company_id='a'")
        _ = await connection.execute("""
            UPDATE flows SET branches = jsonb_set(branches,'{main,nodes,step,llm,fallback_models,0,api_key}','null');
            UPDATE nodes SET llm = '{"provider":"linnex_llm","model":"auto"}';
        """)
        with pytest.raises(RaiseError, match="inheritance or Free"):
            await _apply_sql(connection, migration.upgrade)
        _ = await connection.execute("""UPDATE nodes SET llm = '{"base_url":null,"temperature":0.2}'""")
        await _apply_sql(connection, migration.upgrade)
        assert await connection.fetchval("""
            SELECT (SELECT config = '{"provider":"custom:one","model":"v:1"}' FROM resources WHERE company_id='a')
                AND (SELECT config->>'api_key' = 'unrelated' FROM resources WHERE company_id='b')
                AND (SELECT resources #>> '{x,config,api_key}' = 'keep' FROM tools)
                AND (SELECT NOT (tool_refs #> '{0,resources,x,config}') ? 'folder_id' FROM agent_skills)
                AND (SELECT llm = '{"temperature":0.2}' AND resources #> '{x,config}' = '{"seed":1}' FROM nodes)
                AND nodes #> '{n,llm}' = '{"provider":"linnex_llm","model":"free"}'
                AND nodes #>> '{n,prompt}' = 'unchanged'
                AND NOT (resources #> '{r,config}') ? 'base_url'
                AND branches #> '{main,nodes,step,llm,fallback_models}' =
                    '[{"provider":"custom:one","model":"v:1"},{"provider":"custom:two","model":"v:2"}]'
            FROM flows
        """)
        original = await connection.fetchval("SELECT xmin::text FROM flows")
        await _apply_sql(connection, migration.upgrade)
        assert original == await connection.fetchval("SELECT xmin::text FROM flows")
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_router_key_grants_require_owner_review_for_ambiguous_pairs(chain_database: ChainDatabase) -> None:
    from asyncpg.exceptions import RaiseError

    migration = _migration("migrations.shared.0050_router_key_grants")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE TABLE api_keys (id int PRIMARY KEY, router_policy jsonb, revoked bool NOT NULL DEFAULT false);
            INSERT INTO api_keys (id, router_policy) VALUES
                (1, NULL),
                (2, '{"models":["a","b"],"methods":["responses"],"project_id":"support"}'),
                (3, '{"models":["a"],"methods":["responses","embeddings"]}'),
                (4, '{"models":["a","b"],"methods":["responses","embeddings"]}');
        """)
        with pytest.raises(RaiseError, match="Review multi-model"):
            await _apply_sql(connection, migration.upgrade)
        assert await connection.fetchval("SELECT router_policy ? 'models' FROM api_keys WHERE id=2")
        _ = await connection.execute("UPDATE api_keys SET revoked=true WHERE id=4")
        await _apply_sql(connection, migration.upgrade)
        await _apply_sql(connection, migration.upgrade)
        assert await connection.fetchval("""
            SELECT bool_and(CASE id
                WHEN 1 THEN router_policy IS NULL
                WHEN 2 THEN router_policy='{"grants":{"a":["responses"],"b":["responses"]},"project_id":"support"}'
                WHEN 3 THEN router_policy='{"grants":{"a":["responses","embeddings"]}}'
                WHEN 4 THEN revoked AND router_policy ? 'grants'
            END) FROM api_keys
        """)
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_company_free_route_preserves_fallback_order_and_other_providers(chain_database: ChainDatabase) -> None:
    migration = _migration("migrations.shared.0052_free_model")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE TABLE companies(metadata jsonb);
            INSERT INTO companies VALUES ('{"ai_providers":{
                "llm_chat":{"provider":"linnex_llm","model":"auto","fallback_models":[
                    {"provider":"custom:a","model":"auto"},
                    {"provider":"linnex_llm","model":"auto","temperature":0.4},
                    {"provider":"linnex_llm","model":"groq:pin"}]},
                "llm_vision":{"provider":"other","model":"auto"},
                "unrelated":{"provider":"linnex_llm","model":"auto"}}}');
        """)
        before = await connection.fetchval("SELECT metadata FROM companies")
        for _ in range(2):
            await _apply_sql(connection, migration.upgrade)
            assert await connection.fetchval("""
                SELECT metadata = jsonb_set(jsonb_set($1::jsonb,
                    '{ai_providers,llm_chat,model}', '"free"'),
                    '{ai_providers,llm_chat,fallback_models,1,model}', '"free"')
                FROM companies
            """, before)
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_incremental_a2a_migration_guards_content_and_restores_history(chain_database: ChainDatabase) -> None:
    from asyncpg.exceptions import CheckViolationError, RaiseError, UniqueViolationError

    migration = _migration("migrations.flows.0028_incremental_a2a")
    connection = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await connection.execute("""
            CREATE TABLE chat_project_sessions(company_id text, session_id text);
            CREATE TABLE a2a_task_projections(task_id text PRIMARY KEY, company_id text, task_json jsonb);
            CREATE TABLE a2a_artifact_projections(
                task_id text, company_id text, artifact_id text, ordinal integer, artifact_json jsonb
            );
            CREATE TABLE a2a_task_event_dedup(task_id text, sequence bigint, event_identity text);
            INSERT INTO a2a_task_projections VALUES ('t','c','{"id":"t","artifacts":[
                {"artifactId":"f","name":"response","parts":[{"text":"п"},{"text":"ри"},{"text":"мер"}]},
                {"artifactId":"g","name":"state","parts":[{"text":"hidden"}],"metadata":{"score":0.09999999999999999}}
            ]}'), ('empty','c','{"id":"empty"}');
            INSERT INTO a2a_artifact_projections VALUES
                ('t','c','g',1,'{"artifactId":"g","name":"state","parts":[{"text":"hidden"}],"metadata":{"score":0.1}}'),
                ('t','c','f',0,'{"artifactId":"f","name":"response","parts":[{"text":"п"},{"text":"ри"},{"text":"мер"}]}');
        """)
        await _apply_sql(connection, _migration("migrations.flows.0015_chat_history_search").upgrade)
        for change in (
            "artifact_json - 'parts'",
            "jsonb_set(artifact_json, '{parts,0,text}', to_jsonb('changed'::text))",
            "jsonb_set(artifact_json, '{metadata,score}', '0.0999')",
            "jsonb_set(artifact_json, '{metadata,score}', '1')",
            "artifact_json || '{\"unexpected\":null}'",
        ):
            with pytest.raises(RaiseError, match="A2A snapshot mismatch"):
                async with connection.transaction():
                    _ = await connection.execute(
                        f"UPDATE a2a_artifact_projections SET artifact_json = {change} WHERE ordinal = 1"
                    )
                    await _apply_sql(connection, migration.upgrade)
        async with connection.transaction():
            await _apply_sql(connection, migration.upgrade)
        assert not await connection.fetchval("SELECT bool_or(task_json ? 'artifacts') FROM a2a_task_projections")
        assert await connection.fetchval(
            "SELECT string_agg(chat_artifact_text(artifact_json), ',') FROM a2a_artifact_projections"
        ) == "пример"
        with pytest.raises(CheckViolationError):
            _ = await connection.execute("UPDATE a2a_task_projections SET task_json = '{\"artifacts\":[]}'")
        with pytest.raises(UniqueViolationError):
            _ = await connection.execute("INSERT INTO a2a_task_event_dedup VALUES ('t',1,'a'),('t',1,'b')")
        with pytest.raises(UniqueViolationError):
            _ = await connection.execute("INSERT INTO a2a_task_event_dedup VALUES ('t',1,'a'),('t',2,'a')")
        async with connection.transaction():
            await _apply_sql(connection, migration.downgrade)
        assert await connection.fetchval("""
            SELECT task_json->'artifacts' = (
                SELECT jsonb_agg(artifact_json ORDER BY ordinal) FROM a2a_artifact_projections
            ) FROM a2a_task_projections WHERE task_id = 't'
        """)
        assert await connection.fetchval(
            "SELECT task_json = '{\"id\":\"empty\"}'::jsonb FROM a2a_task_projections WHERE task_id = 'empty'"
        )
    finally:
        await connection.close()


@pytest.mark.asyncio
async def test_program_migration_is_tenant_scoped_repeatable_and_preserves_edits(
    chain_database: ChainDatabase,
) -> None:
    from asyncpg.exceptions import RaiseError

    migration = _migration("migrations.flows.0031_embed_tool_programs")
    db = await open_postgres_connection(chain_database.url, command_timeout=_COMMAND_TIMEOUT_SECONDS)
    try:
        _ = await db.execute("""
            SET search_path = pg_temp;
            CREATE TEMP TABLE tools(
                company_id text, tool_row_id text, tool_id text, parameters_schema jsonb, code text,
                language text, entrypoint text, code_mode text
            );
            CREATE TEMP TABLE nodes(company_id text, node_row_id text, tools jsonb, node_id text);
            CREATE TEMP TABLE flows(company_id text, flow_row_id text, nodes jsonb, branches jsonb);
            CREATE TEMP TABLE agent_skills(company_id text, agent_skill_row_id text, tool_refs jsonb);
            INSERT INTO tools VALUES
                ('A','id','ask_user','{"type":"object","properties":{"a":{"default":null}}}',null,'python',null,'inline_code'),
                ('A','id2','own','{"type":"object","properties":{}}','owned a','go',null,'inline_code'),
                ('A','id4','crm_get_entity',null,null,'python',null,'inline_code'),
                ('A','id5','documents_read','{"type":"object","properties":{"file_id":{"type":"string"}}}',
                    null,'python',null,'inline_code'),
                ('B','id3','own','{"type":"object","properties":{}}','owned b','python',null,'inline_code');
            INSERT INTO flows VALUES ('A','one','{"main":{"tools":[
                "ask_user",{"tool_id":"own"},{"tool_id":"ask_user","code":"local original","params":{"v":1}},
                {"tool_id":"x","node_type":"llm_node","tools":[{"tool_id":"ask_user","tool_exception_as_response":false}]},
                {"tool_id":"i","node_type":"flow"},{"tool_id":"m","code_mode":"mcp_tool"},"calculator",
                "documents_read",
                {"tool_id":"ask_user","code":"# platform:tool-capability:ask_user\\nasync def ask_user(args, state):\\n    return await tools.call(''ask_user'', **dict(args))"},
                {"tool_id":"ask_user","code":"# platform:tool-capability:ask_user\\nasync def ask_user(args, state):\\n    return 17"}
            ]}}','{"test":{"nodes":{"other":{"tools":["own"]}}}}');
            INSERT INTO nodes VALUES ('B','two','["own","next"]','next');
            INSERT INTO agent_skills VALUES ('A','three','[{"tool_id":"ask_user","description":"Skill-bound tool ask_user",
                "parameters_schema":{"type":"object","properties":{}}},
                {"tool_id":"crm_get_entity","description":"Skill-bound tool crm_get_entity"}]');
        """)
        for _pass in range(2):
            await _apply_sql(db, migration.upgrade)
            assert await db.fetchval("SELECT nodes#>>'{main,tools,0,code}' FROM flows") == (
                'async def run(args, state):\n    return await tools.call("ask_user", **args)\n'
            )
            assert await db.fetchval("SELECT nodes#>>'{main,tools,1,code}' FROM flows") == "owned a"
            assert await db.fetchval("SELECT nodes#>>'{main,tools,2,code}' FROM flows") == "local original"
            assert await db.fetchval("SELECT nodes#>>'{main,tools,2,params,v}' FROM flows") == "1"
            nested = "SELECT nodes#>>'{main,tools,3,tools,0,tool_exception_as_response}' FROM flows"
            assert await db.fetchval(nested) == "false"
            assert await db.fetchval("SELECT nodes#>>'{main,tools,6,code}' FROM flows") == (
                'async def run(args, state):\n    return await tools.call("calculator", **args)\n'
            )
            schema = "SELECT nodes#>>'{main,tools,6,parameters_schema,properties,expression,type}' FROM flows"
            assert await db.fetchval(schema) == "string"
            reader = await db.fetchval("SELECT nodes#>>'{main,tools,7,code}' FROM flows")
            assert isinstance(reader, str) and 'tools.call("read_file", refs=[ref]' in reader
            assert await db.fetchval("SELECT nodes#>>'{main,tools,7,tool_id}' FROM flows") == "documents_read"
            assert await db.fetchval("SELECT nodes#>'{main,tools,8,code}' = nodes#>'{main,tools,0,code}' FROM flows")
            assert await db.fetchval("SELECT nodes#>>'{main,tools,9,code}' FROM flows") == (
                "# platform:tool-capability:ask_user\nasync def ask_user(args, state):\n    return 17"
            )
            assert await db.fetchval("SELECT tool_refs#>>'{1,tool_id}' FROM agent_skills") == "crm_get_entity"
            assert await db.fetchval("SELECT tool_refs#>>'{1,code}' FROM agent_skills") == (
                'async def run(args, state):\n    return await tools.call("networkle_get_entity", **args)\n'
            )
            assert await db.fetchval("SELECT branches#>>'{test,nodes,other,tools,0,code}' FROM flows") == "owned a"
            assert await db.fetchval("SELECT tools#>>'{0,code}' FROM nodes") == "owned b"
            assert await db.fetchval("SELECT tools#>>'{1,tool_id}' FROM nodes") == "next"
            key = "SELECT tool_refs#>'{0,parameters_schema,properties,a,default}' = 'null'::jsonb FROM agent_skills"
            assert await db.fetchval(key)
            _ = await db.execute("DELETE FROM tools")
        _ = await db.execute("""INSERT INTO nodes VALUES ('B','unresolved','["missing_abc"]','missing')""")
        with pytest.raises(RaiseError, match=r"Missing program at nodes.tools.unresolved\[0\]"):
            await _apply_sql(db, migration.upgrade)
    finally:
        await db.close()
