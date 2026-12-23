"""Read-only снимок ожиданий Postgres на время convoy. Соединение короткое."""

from __future__ import annotations

import asyncio
import fcntl
import os
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import TypedDict
from urllib.parse import urlparse

from pydantic import TypeAdapter, ValidationError

from core.db.migration_manifest import load_migration_manifest
from core.db.postgres_service_databases import open_postgres_connection
from scripts.testing.paths import write_json
from scripts.testing.resources import RESOURCE_DIR
from tests.fixtures.test_database_env import TEST_POSTGRES_PORT

# Оба представления видят весь кластер. Один снимок на все сервисы с пределом строк на базу.
_LOCK_SQL = """
SELECT * FROM (
SELECT
    a.datname AS database,
    row_number() OVER (PARTITION BY a.datname ORDER BY l.granted, a.pid) AS position_in_db,
    a.pid,
    pg_blocking_pids(a.pid) AS blocking_pids,
    a.state,
    a.wait_event_type,
    a.wait_event,
    EXTRACT(EPOCH FROM (clock_timestamp() - a.xact_start)) AS xact_seconds,
    LEFT(a.query, 300) AS query_preview,
    l.locktype,
    l.mode,
    l.granted
FROM pg_stat_activity AS a
LEFT JOIN pg_locks AS l ON l.pid = a.pid AND NOT l.granted
WHERE a.datname = ANY($1::text[])
  AND a.pid <> pg_backend_pid()
  AND (a.wait_event_type = 'Lock' OR l.granted = false)
) AS activity
WHERE position_in_db <= $2
"""
_BLOCKING_PIDS = TypeAdapter(list[int])
_ROW_LIMIT = 200
_TEST_POSTGRES_HOSTS = frozenset({"localhost", "127.0.0.1"})


class LockRow(TypedDict):
    database: str
    pid: int
    blocking_pids: list[int]
    state: str | None
    wait_event_type: str | None
    wait_event: str | None
    xact_seconds: float | None
    query_preview: str | None
    locktype: str | None
    mode: str | None
    granted: bool | None


class LockSnapshot(TypedDict):
    taken_wall: float
    truncated: bool
    rows: list[LockRow]


def require_test_base_dsn() -> str:
    raw = os.environ.get("DATABASE__SHARED_URL")
    if raw is None or not raw.strip():
        raise RuntimeError(
            "DATABASE__SHARED_URL is not set; timing lock snapshot needs the test Postgres URL"
        )
    _assert_test_postgres(raw)
    return raw


def take_lock_snapshot(*, taken_wall: float) -> LockSnapshot:
    return asyncio.run(_read_locks(taken_wall=taken_wall))


def monitor_snapshot(*, now: float, period: float) -> LockSnapshot | None:
    """Coalesce cluster-wide samples from xdist, mobile and load controllers in one run."""
    directory = os.environ.get(RESOURCE_DIR)
    if not directory:
        return take_lock_snapshot(taken_wall=now)
    snapshot = Path(directory) / "pg-waits.json"
    with snapshot.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # Never hold up the heartbeat monitor. Revisit on the next tick.
            return None
        if snapshot.exists():
            recent = TypeAdapter(LockSnapshot).validate_json(snapshot.read_bytes(), strict=True)
            if abs(now - recent["taken_wall"]) <= period:
                return recent
        current = take_lock_snapshot(taken_wall=now)
        write_json(snapshot, current)
        return current


def parse_lock_row(database: str, record: Mapping[str, object]) -> LockRow:
    granted = record["granted"]
    if granted is not None and not isinstance(granted, bool):
        raise RuntimeError(f"pg_locks.granted must be bool or null, got {granted!r}")
    try:
        blockers = _BLOCKING_PIDS.validate_python(record.get("blocking_pids", []), strict=True)
    except ValidationError as exc:
        raise RuntimeError("pg_blocking_pids must return a list of integer PIDs") from exc
    return LockRow(
        blocking_pids=blockers,
        database=database,
        pid=_require_pid(record["pid"]),
        state=_optional_text(record["state"]),
        wait_event_type=_optional_text(record["wait_event_type"]),
        wait_event=_optional_text(record["wait_event"]),
        xact_seconds=_optional_seconds(record["xact_seconds"]),
        query_preview=_optional_text(record["query_preview"]),
        locktype=_optional_text(record["locktype"]),
        mode=_optional_text(record["mode"]),
        granted=granted,
    )


def waiting_rows(rows: list[LockRow]) -> list[LockRow]:
    return [
        row
        for row in rows
        if row["granted"] is False or row["wait_event_type"] == "Lock"
    ]


def lock_summary(row: LockRow) -> str:
    # pg_locks, pg_stat_activity and pg_blocking_pids can observe different
    # instants. An ungranted lock alone does not identify a blocking session.
    status = "BLOCKED" if row["blocking_pids"] else "WAIT"
    age = row["xact_seconds"]
    transaction = f"{age:.2f}s" if age is not None else "-"
    return (
        f"{status} db={row['database']} pid={row['pid']} blocked_by={row['blocking_pids']} "
        f"wait={row['wait_event'] or '-'} lock={row['locktype'] or '-'} "
        f"mode={row['mode'] or '-'} xact={transaction}"
    )


async def _read_locks(*, taken_wall: float) -> LockSnapshot:
    base_dsn = require_test_base_dsn()
    names = list(load_migration_manifest().postgres.databases)
    # command_timeout excludes connection establishment. Keep the entire
    # snapshot shorter than the monitor join deadline, even on a stalled TCP dial.
    async with asyncio.timeout(10):
        connection = await open_postgres_connection(base_dsn, command_timeout=10)
        try:
            records = await connection.fetch(_LOCK_SQL, names, _ROW_LIMIT + 1)
        finally:
            async with asyncio.timeout(2):
                await connection.close()
    rows: list[LockRow] = []
    truncated = False
    for record in records:
        position, database = record["position_in_db"], record["database"]
        if not isinstance(position, int) or not isinstance(database, str):
            raise RuntimeError("Invalid PostgreSQL lock snapshot")
        if position > _ROW_LIMIT:
            truncated = True
            continue
        rows.append(parse_lock_row(database, dict(record)))
    return LockSnapshot(taken_wall=taken_wall, truncated=truncated, rows=rows)


def _assert_test_postgres(dsn: str) -> None:
    parsed = urlparse(dsn)
    if parsed.hostname not in _TEST_POSTGRES_HOSTS:
        raise RuntimeError(
            f"timing lock snapshot refuses host {parsed.hostname!r}; only test localhost"
        )
    if parsed.port != TEST_POSTGRES_PORT:
        raise RuntimeError(
            f"timing lock snapshot refuses port {parsed.port}; only {TEST_POSTGRES_PORT}"
        )


def _require_pid(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeError(f"pg_stat_activity.pid must be int, got {value!r}")
    return value


def _optional_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise RuntimeError(f"expected text or null from Postgres, got {value!r}")
    return value


def _optional_seconds(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise RuntimeError(f"xact_seconds must be numeric or null, got {value!r}")
    return float(value)
