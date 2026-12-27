"""
Сброс тестовой БД (TRUNCATE managed-таблиц) и Redis (FLUSHDB) перед прогоном тестов.

Назначение: устранить накопленный мусор в `agentlab_postgres_test` и
`agentlab_redis_test` между прогонами тестов. Без этого:
  - dedup pgvector-поиск замедляется на накопленных vector_documents
    (см. `apps/networkle/services/entity_service.py::_deduplicate_entities`)
  - 60-секундный polling task'ов (`tests/networkle/knowledge_import_helpers.py`)
    не успевает дождаться завершения analyze, тесты падают по timeout
  - flaky-эффекты на test_02_entity_types / test_17_company_init из-за
    отсутствия ORDER BY и накопленного списка типов company `system`

Канон:
  - TRUNCATE всех user-таблиц (кроме oxyde_migrations) во всех platform service-БД
  - `sandbox_programs` хранит только записи с образом на диске: программа с тем же
    ключом не собирается в VM заново
  - БД `openfga` не трогаем: её схемой владеет `openfga migrate`, truncate её ломает
  - `pg_terminate_backend` всех сторонних сессий перед TRUNCATE
  - если backend завис в `BgworkerShutdown` и terminate не снимает lock'и —
    один `docker restart agentlab_postgres_test` и повтор drain
  - `session_replication_role = replica` — отключает FK-триггеры, TRUNCATE <5s
  - TRUNCATE ... RESTART IDENTITY CASCADE одним запросом
  - FLUSHDB Redis DB 0/1 — убирает `mock_llm:*`, `session:*`, `taskiq:*` ключи

Защита от случайного запуска не на тестовом окружении: скрипт принимает
URL только с портом 54322 (Postgres test) и 63792 (Redis test). На любой
другой порт — `RuntimeError`.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import cast
from urllib.parse import urlparse

import asyncpg
import redis.asyncio as redis_asyncio
from asyncpg.exceptions import (
    InvalidCatalogNameError,
    LockNotAvailableError,
    PostgresError,
    QueryCanceledError,
)

from core.db.migration_manifest import load_migration_manifest
from core.db.parallel import across_databases
from core.utils.time import utcnow_iso
from scripts.testing.sandbox_kata import published_image

# OpenFGA владеет своей схемой. TRUNCATE ломает migrate:
# "failed to get db version: no next version found".
_SKIP_TRUNCATE_DATABASES = frozenset({"openfga"})

# Программы Sandbox адресованы содержимым, их образы лежат вне Postgres.
_PUBLICATIONS = "sandbox_programs"

_TEST_POSTGRES_PORT = 54322
_TEST_REDIS_PORT = 63792
_TEST_POSTGRES_HOSTS = {"localhost", "127.0.0.1"}

# Defaults совпадают с tests/fixtures/test_database_env.py.
_DEFAULT_POSTGRES_DSN = "postgresql://platform_user:admin@localhost:54322"
_DEFAULT_REDIS_HOST = "localhost"
_TEST_INFRA_EPOCH_FILE = Path("/tmp/platform_test_infra_epoch")
_TEST_POSTGRES_CONTAINER = "agentlab_postgres_test"
_TRUNCATE_ATTEMPTS = 5
_TRUNCATE_RETRY_SLEEP_SECONDS = 0.2
_TERMINATE_WAIT_SECONDS = 5.0
_SESSION_DRAIN_ATTEMPTS = 20
_POSTGRES_RESTART_READY_ATTEMPTS = 60
_POSTGRES_RESTART_READY_SLEEP_SECONDS = 0.5


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _assert_test_postgres(dsn: str) -> None:
    parsed = urlparse(dsn)
    if parsed.hostname not in _TEST_POSTGRES_HOSTS:
        raise RuntimeError(
            "db_test_reset.py запрещено выполнять не на тестовом Postgres "
            + f"(host {parsed.hostname!r}). Разрешены только {_TEST_POSTGRES_HOSTS}."
        )
    if parsed.port != _TEST_POSTGRES_PORT:
        raise RuntimeError(
            "db_test_reset.py запрещено выполнять не на тестовом Postgres "
            + f"(порт {parsed.port}). Тестовый порт — {_TEST_POSTGRES_PORT}."
        )


def _assert_test_redis(host: str, port: int) -> None:
    if host not in _TEST_POSTGRES_HOSTS:
        raise RuntimeError(
            "db_test_reset.py запрещено выполнять не на тестовом Redis "
            + f"(host {host!r}). Разрешены только {_TEST_POSTGRES_HOSTS}."
        )
    if port != _TEST_REDIS_PORT:
        raise RuntimeError(
            "db_test_reset.py запрещено выполнять не на тестовом Redis "
            + f"(порт {port}). Тестовый порт — {_TEST_REDIS_PORT}."
        )


async def _terminate_other_sessions(conn: asyncpg.Connection) -> int:
    total = await conn.fetchval(
        """
        SELECT count(*) FILTER (WHERE pg_terminate_backend(pid))
        FROM pg_stat_activity
        WHERE datname = current_database() AND pid <> pg_backend_pid()
        """
    )
    if not isinstance(total, int):
        raise TypeError("Postgres did not return a session count")
    return total


def _restart_test_postgres_container() -> None:
    """Перезапускает тестовый Postgres — единственный способ снять backend в BgworkerShutdown."""
    result = subprocess.run(
        ["docker", "restart", _TEST_POSTGRES_CONTAINER],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        stdout = (result.stdout or "").strip()
        detail = stderr or stdout or f"exit_code={result.returncode}"
        raise RuntimeError(
            f"db_test_reset: не удалось перезапустить {_TEST_POSTGRES_CONTAINER!r}: {detail}"
        )
    print(
        f"db_test_reset: перезапущен {_TEST_POSTGRES_CONTAINER!r} "
        + "(неубиваемые backend'и после pg_terminate_backend)"
    )


async def _wait_test_postgres_ready(
    *,
    user: str | None,
    password: str | None,
    host: str | None,
    port: int | None,
    database: str,
) -> None:
    last_error: Exception | None = None
    for _ in range(_POSTGRES_RESTART_READY_ATTEMPTS):
        try:
            conn = await asyncpg.connect(
                user=user,
                password=password,
                host=host,
                port=port,
                database=database,
            )
        except (PostgresError, OSError, ConnectionError) as exc:
            last_error = exc
            await asyncio.sleep(_POSTGRES_RESTART_READY_SLEEP_SECONDS)
            continue
        try:
            _ = await conn.execute("SELECT 1")
        finally:
            await conn.close()
        return
    if last_error is None:
        raise RuntimeError(
            f"db_test_reset: Postgres не поднялся после restart ({_TEST_POSTGRES_CONTAINER!r})"
        )
    raise RuntimeError(
        f"db_test_reset: Postgres не поднялся после restart ({_TEST_POSTGRES_CONTAINER!r}): "
        + f"{last_error}"
    ) from last_error


class _SessionsStuck(RuntimeError):
    """The cluster still has owners after all termination attempts."""


async def _drain_other_sessions(conn: asyncpg.Connection, *, db_name: str) -> int:
    """Терминирует чужие backend'и до полного исчезновения granted lock'ов."""
    total = 0
    for _ in range(_SESSION_DRAIN_ATTEMPTS):
        killed = await _terminate_other_sessions(conn)
        total += killed
        polls = max(1, int(_TERMINATE_WAIT_SECONDS / 0.05)) if killed else 1
        for _ in range(polls):
            if not await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM pg_locks l JOIN pg_stat_activity a ON l.pid = a.pid
                    WHERE l.pid <> pg_backend_pid() AND l.granted
                      AND a.datname = current_database()
                )
                """
            ):
                return total
            await asyncio.sleep(0.05 if killed else 0.25)
    remaining = await _print_lock_diagnostics(conn, db_name)
    raise _SessionsStuck(
        f"db_test_reset: не удалось снять lock'и в {db_name!r} "
        + f"после terminate (pids={remaining}). Остановите test_stack: "
        + "uv run python -m scripts.testing.stack down"
    )


async def _print_lock_diagnostics(conn: asyncpg.Connection, db_name: str) -> list[int]:
    """Печатает текущие lock'и чужих pid в этой БД и возвращает pid'ы блокеров."""
    print(f"  [{db_name}] TRUNCATE lock timeout — диагностика lock'ов:")
    locks = await conn.fetch(
        """
        SELECT l.locktype, l.mode, l.pid, c.relname, a.query
        FROM pg_locks l
        LEFT JOIN pg_class c ON l.relation = c.oid
        LEFT JOIN pg_stat_activity a ON l.pid = a.pid
        WHERE l.pid <> pg_backend_pid()
          AND l.granted = true
          AND a.datname = current_database()
        ORDER BY l.locktype, l.mode
        """
    )
    blocker_pids: set[int] = set()
    for row in locks:
        pid = row["pid"]
        if isinstance(pid, int):
            blocker_pids.add(pid)
        query = row["query"]
        q = (query if isinstance(query, str) else "")[:60].replace("\n", " ")
        print(
            f"    {row['locktype']} {row['mode']} pid={pid} "
            + f"rel={row['relname']} q={q!r}"
        )
    return sorted(blocker_pids)


async def _truncate_with_retries(
    conn: asyncpg.Connection,
    *,
    db_name: str,
    quoted_tables: str,
) -> bool:
    """TRUNCATE с повторной зачисткой сессий на race с переподключившимися сервисами."""
    for attempt in range(1, _TRUNCATE_ATTEMPTS + 1):
        try:
            # Roll back the short deadline before inspecting locks on a busy test host.
            async with conn.transaction():
                _ = await conn.execute("SET LOCAL statement_timeout = '5s'")
                _ = await conn.execute(f"TRUNCATE TABLE {quoted_tables} RESTART IDENTITY CASCADE")
            return True
        except (QueryCanceledError, LockNotAvailableError):
            _ = await _print_lock_diagnostics(conn, db_name)
            killed_total = await _terminate_other_sessions(conn)
            if killed_total:
                print(
                    f"  [{db_name}] TRUNCATE retry {attempt}/{_TRUNCATE_ATTEMPTS}: "
                    + f"завершено блокирующих/сторонних сессий: {killed_total}"
                )
            if attempt >= _TRUNCATE_ATTEMPTS:
                return False
            await asyncio.sleep(_TRUNCATE_RETRY_SLEEP_SECONDS * attempt)
    return False


async def delete_tables_fallback(
    conn: asyncpg.Connection,
    *,
    db_name: str,
    tables: list[str],
) -> None:
    """Fallback для stale AccessShareLock: DELETE совместим с обычным SELECT."""
    print(
        f"  [{db_name}] TRUNCATE заблокирован после {_TRUNCATE_ATTEMPTS} попыток; "
        + "fallback DELETE + reset sequences"
    )
    for table in tables:
        _ = await conn.execute(f"DELETE FROM {_quote_ident(table)}")

    # Match TRUNCATE ... RESTART IDENTITY. The migration journal and retained
    # Sandbox publications must keep their sequences, as must independent counters.
    sequences = await conn.fetch(
        """
        SELECT seq.oid::regclass::text AS sequence_name
        FROM unnest($1::text[]) AS cleared(table_name)
        JOIN pg_depend d ON d.refobjid = to_regclass(quote_ident(cleared.table_name))
        JOIN pg_class seq ON seq.oid = d.objid AND seq.relkind = 'S'
        WHERE d.classid = 'pg_class'::regclass AND d.refclassid = 'pg_class'::regclass
          AND d.deptype IN ('a', 'i') AND d.refobjsubid > 0
        """,
        tables,
    )
    for row in sequences:
        _ = await conn.execute(f"ALTER SEQUENCE {row['sequence_name']} RESTART")


async def discard_lost_publications(conn: asyncpg.Connection) -> int:
    """Оставляет публикации, образ которых есть в хранилище. Возвращает их число.

    Ключ программы вычислен из исходников, команды и дайджестов окружения, поэтому
    та же программа в следующем прогоне не требует сборочной VM. Запись без образа
    вредна: повторная сборка обязана совпасть с её дайджестом байт в байт.
    """
    rows = await conn.fetch("SELECT program_id, company_id, manifest_digest FROM sandbox_programs")

    def lost() -> list[str]:
        return [
            str(row["program_id"]) for row in rows
            if not published_image(str(row["company_id"]), str(row["manifest_digest"])).is_file()
        ]

    missing = await asyncio.to_thread(lost)
    _ = await conn.execute("DELETE FROM sandbox_programs WHERE program_id = ANY($1::text[])", missing)
    return len(rows) - len(missing)


async def _truncate_database(base_dsn: str, db_name: str) -> int:
    """Clean one service database. Only the cluster owner may restart Postgres."""
    parsed = urlparse(base_dsn)
    user = parsed.username
    password = parsed.password
    host = parsed.hostname
    port = parsed.port

    try:
        conn = await asyncpg.connect(
            user=user,
            password=password,
            host=host,
            port=port,
            database=db_name,
        )
    except InvalidCatalogNameError:
        print(f"  [{db_name}] БД отсутствует, пропуск")
        return 0

    try:
        total_killed = await _drain_other_sessions(conn, db_name=db_name)
        if total_killed:
            print(f"  [{db_name}] завершено сторонних сессий: {total_killed}")

        rows = await conn.fetch(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_type = 'BASE TABLE'
              AND table_name <> 'oxyde_migrations'
            """
        )
        tables = [str(row["table_name"]) for row in rows]
        if not tables:
            print(f"  [{db_name}] нет user-таблиц, пропуск")
            return 0

        # `session_replication_role = replica` отключает FK enforcement.
        # TRUNCATE ... CASCADE не проверяет FK и не ждёт блокировок.
        _ = await conn.execute("SET session_replication_role = replica")
        _ = await conn.execute("SET statement_timeout = '60s'")
        _ = await conn.execute("SET lock_timeout = '5s'")

        if _PUBLICATIONS in tables:
            tables.remove(_PUBLICATIONS)
            kept = await discard_lost_publications(conn)
            print(f"  [{db_name}] {_PUBLICATIONS}: сохранено {kept}")

        quoted = ", ".join(_quote_ident(name) for name in tables)
        truncated = await _truncate_with_retries(conn, db_name=db_name, quoted_tables=quoted)
        if not truncated:
            await delete_tables_fallback(conn, db_name=db_name, tables=tables)
        mode = "TRUNCATE" if truncated else "DELETE fallback"
        print(f"  [{db_name}] {mode}: {len(tables)} таблиц")
        return len(tables)
    finally:
        await conn.close()


async def _flush_redis(host: str, port: int, db: int) -> None:
    client = redis_asyncio.Redis(host=host, port=port, db=db)
    try:
        flush = cast(Callable[[], Awaitable[bool]], client.flushdb)
        if not await flush():
            raise RuntimeError(f"Redis DB {db} did not confirm FLUSHDB")
        print(f"  [redis db={db}] FLUSHDB ok")
    finally:
        await client.aclose()


async def _main() -> int:
    base_dsn = _DEFAULT_POSTGRES_DSN
    _assert_test_postgres(base_dsn)

    redis_host = _DEFAULT_REDIS_HOST
    redis_port = _TEST_REDIS_PORT
    _assert_test_redis(redis_host, redis_port)

    print(f"Сброс тестовой БД: postgres={urlparse(base_dsn).hostname}:{urlparse(base_dsn).port}")
    databases = load_migration_manifest().postgres.databases
    if not databases:
        raise RuntimeError("migrations/services.json не содержит postgres.databases")
    targets = [name for name in databases if name not in _SKIP_TRUNCATE_DATABASES]

    async def clean(name: str) -> int | None:
        try:
            return await _truncate_database(base_dsn, name)
        except _SessionsStuck as exc:
            print(exc, file=sys.stderr)
            return None

    counts = await across_databases(targets, clean)
    blocked = [name for name, count in counts.items() if count is None]
    if blocked:
        # Every connection from the first pass has closed. Retry only blocked databases.
        _restart_test_postgres_container()
        parsed = urlparse(base_dsn)
        await _wait_test_postgres_ready(
            user=parsed.username, password=parsed.password, host=parsed.hostname,
            port=parsed.port, database=blocked[0],
        )

        async def retry(name: str) -> int:
            return await _truncate_database(base_dsn, name)

        counts.update(await across_databases(blocked, retry))
    total = sum(count for count in counts.values() if count is not None)
    print(f"Postgres: очищено {total} таблиц в {len(counts)} БД")

    print(f"Сброс тестового Redis: {redis_host}:{redis_port}")
    async with asyncio.TaskGroup() as tasks:
        for db in (0, 1):
            _ = tasks.create_task(_flush_redis(redis_host, redis_port, db))

    _ = _TEST_INFRA_EPOCH_FILE.write_text(utcnow_iso(), encoding="utf-8")
    print("db_test_reset: готово")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
