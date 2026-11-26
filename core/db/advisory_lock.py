"""Сессионный advisory lock Postgres на отдельном соединении.

Lock живёт вместе со своим соединением: держатель коммитит короткие транзакции на пуле Oxyde,
а секция остаётся сериализованной независимо от их границ. Один ключ — `hashtext($1)`, два
ключа — `hashtext($1), hashtext($2)`: у Postgres это разные пространства lock-ов.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from core.db.postgres_service_databases import open_postgres_connection

# try-lock и unlock не ждут чужого держателя: таймаут покрывает только сетевую задержку.
_TRY_LOCK_COMMAND_TIMEOUT_SECONDS = 30.0


def _lock_sql(function: str, keys: tuple[str, ...]) -> str:
    if len(keys) == 1:
        return f"SELECT {function}(hashtext($1))"
    if len(keys) == 2:
        return f"SELECT {function}(hashtext($1), hashtext($2))"
    raise ValueError(f"{function}: advisory lock takes one or two keys, got {len(keys)}")


def _require_url(database_url: str | None, keys: tuple[str, ...]) -> str:
    if database_url is None or database_url == "":
        raise ValueError(f"advisory lock {keys[0]!r}: database URL is not set")
    return database_url


@asynccontextmanager
async def session_advisory_lock(
    database_url: str | None, *keys: str, wait_timeout: float
) -> AsyncGenerator[None]:
    """Ждёт `pg_advisory_lock` не дольше `wait_timeout` секунд и держит его до выхода из блока."""
    lock_sql = _lock_sql("pg_advisory_lock", keys)
    connection = await open_postgres_connection(_require_url(database_url, keys), command_timeout=wait_timeout)
    try:
        _ = await connection.execute(lock_sql, *keys)
        try:
            yield
        finally:
            _ = await connection.execute(_lock_sql("pg_advisory_unlock", keys), *keys)
    finally:
        await connection.close()


@asynccontextmanager
async def try_session_advisory_lock(database_url: str | None, *keys: str) -> AsyncGenerator[bool]:
    """`True` — lock взят до выхода из блока; `False` — его держит другой процесс."""
    lock_sql = _lock_sql("pg_try_advisory_lock", keys)
    connection = await open_postgres_connection(
        _require_url(database_url, keys), command_timeout=_TRY_LOCK_COMMAND_TIMEOUT_SECONDS
    )
    try:
        acquired = await connection.fetchval(lock_sql, *keys)
        if not isinstance(acquired, bool):
            raise RuntimeError(f"pg_try_advisory_lock returned {type(acquired).__name__}")
        try:
            yield acquired
        finally:
            if acquired:
                _ = await connection.execute(_lock_sql("pg_advisory_unlock", keys), *keys)
    finally:
        await connection.close()
