"""
Сброс тестовой БД (TRUNCATE managed-таблиц) и Redis (FLUSHDB) перед прогоном тестов.

Назначение: устранить накопленный мусор в `agentlab_postgres_test` и
`agentlab_redis_test` между прогонами тестов. Без этого:
  - dedup pgvector-поиск замедляется на накопленных vector_documents
    (см. `apps/crm/services/entity_service.py::_deduplicate_entities`)
  - 60-секундный polling task'ов (`tests/crm/knowledge_import_helpers.py`)
    не успевает дождаться завершения analyze, тесты падают по timeout
  - flaky-эффекты на test_02_entity_types / test_17_company_init из-за
    отсутствия ORDER BY и накопленного списка типов company `system`

Канон:
  - TRUNCATE всех user-таблиц (кроме oxyde_migrations) во всех platform service-БД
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
from datetime import UTC, datetime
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

# OpenFGA владеет своей схемой. TRUNCATE ломает migrate:
# "failed to get db version: no next version found".
_SKIP_TRUNCATE_DATABASES = frozenset({"openfga"})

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
    """Закрывает все прочие подключения к текущей БД (кроме этого соединения).

    1. Терминируем ВСЕХ других.
    2. ЖДЁМ (до 30s), пока pg_locks не покажет 0 сторонних granted lock'ов.
    Возвращает суммарное число терминированных.
    """
    total = 0
    rows = await conn.fetch(
        """
        SELECT pid
        FROM pg_stat_activity
        WHERE datname = current_database()
          AND pid <> pg_backend_pid()
        """
    )
    pids = [row["pid"] for row in rows]
    for pid in pids:
        terminated = await conn.fetchval(
            "SELECT pg_terminate_backend($1)", pid
        )
        if terminated:
            total += 1

    if total:
        attempts = max(1, int(_TERMINATE_WAIT_SECONDS / 0.05))
        for _ in range(attempts):
            locks = await conn.fetch(
                """
                SELECT 1
                FROM pg_locks l
                LEFT JOIN pg_stat_activity a ON l.pid = a.pid
                WHERE l.pid <> pg_backend_pid()
                  AND l.granted = true
                  AND a.datname = current_database()
                LIMIT 1
                """
            )
            if not locks:
                break
            await asyncio.sleep(0.05)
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


async def _drain_other_sessions(conn: asyncpg.Connection, *, db_name: str) -> int:
    """Терминирует чужие backend'и до полного исчезновения granted lock'ов."""
    total = 0
    for _ in range(_SESSION_DRAIN_ATTEMPTS):
        killed = await _terminate_other_sessions(conn)
        total += killed
        locks = await conn.fetch(
            """
            SELECT 1
            FROM pg_locks l
            LEFT JOIN pg_stat_activity a ON l.pid = a.pid
            WHERE l.pid <> pg_backend_pid()
              AND l.granted = true
              AND a.datname = current_database()
            LIMIT 1
            """
        )
        if not locks:
            return total
        await asyncio.sleep(0.25)
    remaining = await _print_lock_diagnostics(conn, db_name)
    raise RuntimeError(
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


async def _terminate_pids(conn: asyncpg.Connection, pids: list[int]) -> int:
    """Best-effort terminate для конкретных pid. Возвращает число успешно завершённых."""
    total = 0
    for pid in pids:
        terminated = await conn.fetchval("SELECT pg_terminate_backend($1)", pid)
        if terminated:
            total += 1
    return total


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
            blocker_pids = await _print_lock_diagnostics(conn, db_name)
            killed_blockers = await _terminate_pids(conn, blocker_pids)
            killed_sessions = await _terminate_other_sessions(conn)
            killed_total = killed_blockers + killed_sessions
            if killed_total:
                print(
                    f"  [{db_name}] TRUNCATE retry {attempt}/{_TRUNCATE_ATTEMPTS}: "
                    + f"завершено блокирующих/сторонних сессий: {killed_total}"
                )
            if attempt >= _TRUNCATE_ATTEMPTS:
                return False
            await asyncio.sleep(_TRUNCATE_RETRY_SLEEP_SECONDS * attempt)
    return False


async def _delete_tables_fallback(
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

    sequences = await conn.fetch(
        """
        SELECT sequence_name
        FROM information_schema.sequences
        WHERE sequence_schema = 'public'
        """
    )
    for row in sequences:
        _ = await conn.execute(f"ALTER SEQUENCE {_quote_ident(str(row['sequence_name']))} RESTART WITH 1")


async def _truncate_database(
    base_dsn: str,
    db_name: str,
    *,
    postgres_restarted: bool,
) -> tuple[int, bool]:
    """Truncate всех user-таблиц одной БД. Возвращает (число таблиц, postgres_restarted).

    Принцип: каждый TRUNCATE <5s (statement_timeout + lock_timeout = 5s).
    Для надёжности:
    1. Повторяем terminate сессий пока не убьём все.
    2. SET session_replication_role = replica — отключает FK-триггеры,
       TRUNCATE ... CASCADE выполняется без блокировок по FK.
    3. Диагностика и поштучный DELETE используют отдельный лимит в 60 секунд.
    """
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
        return 0, postgres_restarted

    try:
        total_killed = 0
        for drain_attempt in range(2):
            try:
                total_killed = await _drain_other_sessions(conn, db_name=db_name)
                break
            except RuntimeError:
                if drain_attempt == 1 or postgres_restarted:
                    raise
                await conn.close()
                _restart_test_postgres_container()
                await _wait_test_postgres_ready(
                    user=user,
                    password=password,
                    host=host,
                    port=port,
                    database=db_name,
                )
                postgres_restarted = True
                conn = await asyncpg.connect(
                    user=user,
                    password=password,
                    host=host,
                    port=port,
                    database=db_name,
                )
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
            return 0, postgres_restarted

        # `session_replication_role = replica` отключает FK enforcement.
        # TRUNCATE ... CASCADE не проверяет FK и не ждёт блокировок.
        _ = await conn.execute("SET session_replication_role = replica")
        _ = await conn.execute("SET statement_timeout = '60s'")
        _ = await conn.execute("SET lock_timeout = '5s'")

        quoted = ", ".join(_quote_ident(name) for name in tables)
        truncated = await _truncate_with_retries(conn, db_name=db_name, quoted_tables=quoted)
        if not truncated:
            await _delete_tables_fallback(conn, db_name=db_name, tables=tables)
        mode = "TRUNCATE" if truncated else "DELETE fallback"
        print(f"  [{db_name}] {mode}: {len(tables)} таблиц")
        return len(tables), postgres_restarted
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
    total_tables = 0
    postgres_restarted = False
    for db_name in databases:
        if db_name in _SKIP_TRUNCATE_DATABASES:
            print(f"  [{db_name}] пропуск (не platform Alembic schema)")
            continue
        table_count, postgres_restarted = await _truncate_database(
            base_dsn,
            db_name,
            postgres_restarted=postgres_restarted,
        )
        total_tables += table_count
    truncated_db_count = sum(
        1 for name in databases if name not in _SKIP_TRUNCATE_DATABASES
    )
    print(f"Postgres: очищено {total_tables} таблиц в {truncated_db_count} БД")

    print(f"Сброс тестового Redis: {redis_host}:{redis_port}")
    for db in (0, 1):
        await _flush_redis(redis_host, redis_port, db)

    _ = _TEST_INFRA_EPOCH_FILE.write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
    print("db_test_reset: готово")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
