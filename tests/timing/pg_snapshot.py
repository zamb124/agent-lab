"""Read-only снимок ожиданий Postgres на время convoy. Соединение короткое."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import TypedDict
from urllib.parse import urlparse

import asyncpg

from core.types import parse_json_object

# Имена баз совпадают с scripts/testing/db_profile.py: снимок должен видеть те же БД.

# 201-я строка только чтобы увидеть, что снимок обрезан, и не тащить весь pg_locks.
_LOCK_SQL = """
SELECT
    a.pid,
    a.state,
    a.wait_event_type,
    a.wait_event,
    EXTRACT(EPOCH FROM (clock_timestamp() - a.xact_start)) AS xact_seconds,
    LEFT(a.query, 300) AS query_preview,
    l.locktype,
    l.mode,
    l.granted
FROM pg_stat_activity AS a
LEFT JOIN pg_locks AS l ON l.pid = a.pid
WHERE a.datname = current_database()
  AND a.pid <> pg_backend_pid()
  AND (
    a.wait_event_type IS NOT NULL
    OR l.granted = false
    OR (
      a.xact_start IS NOT NULL
      AND EXTRACT(EPOCH FROM (clock_timestamp() - a.xact_start)) > 1
    )
  )
LIMIT 201
"""
_ROW_LIMIT = 200
_TEST_POSTGRES_PORT = 54322
_TEST_POSTGRES_HOSTS = frozenset({"localhost", "127.0.0.1"})
_REPO_ROOT = Path(__file__).resolve().parents[2]
_MANIFEST_PATH = _REPO_ROOT / "migrations" / "services.json"


class LockRow(TypedDict):
    database: str
    pid: int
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


def parse_lock_row(database: str, record: Mapping[str, object]) -> LockRow:
    granted = record["granted"]
    if granted is not None and not isinstance(granted, bool):
        raise RuntimeError(f"pg_locks.granted must be bool or null, got {granted!r}")
    return LockRow(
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


async def _read_locks(*, taken_wall: float) -> LockSnapshot:
    base_dsn = require_test_base_dsn()
    rows: list[LockRow] = []
    truncated = False
    for database_name in _service_database_names():
        connection = await _open_database(database_name, base_dsn)
        try:
            records = await connection.fetch(_LOCK_SQL)
        finally:
            await connection.close()
        if len(records) > _ROW_LIMIT:
            truncated = True
            records = records[:_ROW_LIMIT]
        for record in records:
            rows.append(
                parse_lock_row(
                    database_name,
                    {
                        "pid": record["pid"],
                        "state": record["state"],
                        "wait_event_type": record["wait_event_type"],
                        "wait_event": record["wait_event"],
                        "xact_seconds": record["xact_seconds"],
                        "query_preview": record["query_preview"],
                        "locktype": record["locktype"],
                        "mode": record["mode"],
                        "granted": record["granted"],
                    },
                )
            )
    return LockSnapshot(taken_wall=taken_wall, truncated=truncated, rows=rows)


def _assert_test_postgres(dsn: str) -> None:
    parsed = urlparse(dsn)
    if parsed.hostname not in _TEST_POSTGRES_HOSTS:
        raise RuntimeError(
            f"timing lock snapshot refuses host {parsed.hostname!r}; only test localhost"
        )
    if parsed.port != _TEST_POSTGRES_PORT:
        raise RuntimeError(
            f"timing lock snapshot refuses port {parsed.port}; only {_TEST_POSTGRES_PORT}"
        )


def _service_database_names() -> list[str]:
    manifest = parse_json_object(_MANIFEST_PATH.read_text(encoding="utf-8"), "services.json")
    services = manifest.get("services")
    if not isinstance(services, list) or not services:
        raise RuntimeError("migrations/services.json has no services")
    names: list[str] = []
    seen: set[str] = set()
    for service in services:
        if not isinstance(service, dict):
            raise RuntimeError("migrations/services.json service entry must be an object")
        service_name = service.get("name")
        if not isinstance(service_name, str) or not service_name:
            raise RuntimeError("migrations/services.json service is missing name")
        database_name = _database_name(service_name)
        if database_name in seen:
            continue
        seen.add(database_name)
        names.append(database_name)
    if not names:
        raise RuntimeError("migrations/services.json produced no databases")
    return names


def _database_name(service_name: str) -> str:
    if service_name == "shared":
        return "platform_shared"
    if service_name == "flows":
        return "platform_agents"
    return f"platform_{service_name}"


async def _open_database(database_name: str, base_dsn: str):
    parsed = urlparse(base_dsn)
    host = parsed.hostname
    port = parsed.port
    user = parsed.username
    password = parsed.password
    if host is None or port is None or user is None or password is None:
        raise RuntimeError("test Postgres URL is incomplete")
    return await asyncpg.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database_name,
        ssl="disable",
        timeout=10,
        command_timeout=10,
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
