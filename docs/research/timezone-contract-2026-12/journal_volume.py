"""Репетиция Realtime 0005. Только одноразовый PostgreSQL, синтетические данные."""

import asyncio
import secrets
from contextlib import ExitStack
from time import monotonic

import asyncpg
from oxyde import db
from oxyde.migrations import apply_migrations

from apps.realtime.models.platform_event_log import TIMER_RECIPIENTS_SQL, PlatformEventLog

from .recovery import port, postgres
from .rehearse import connect

DIRECTORY = "migrations/realtime"
TARGET = "0005_timer_journal"
INDEX = "platform_event_log_timer_idx"
INSERT = """
    INSERT INTO platform_event_log
        (event_id, type, company_id, meta, processing_state, created_at, updated_at, payload, delivery)
    SELECT k::text, CASE WHEN k%10=0 THEN 'notify/calendar/reminder' ELSE 'probe/sample' END,
        (k/30%100)::text, '{}', 'done', now(), now(),
        CASE WHEN k%10=0 THEN jsonb_build_object(
            'service', 'calendar', 'presentation', jsonb_build_object(
                'timer_id', (k/30)::text, 'end_timer', k%30=20,
                'timer_revision', CASE WHEN k%30=0 THEN '2026-10-25T00:30:00.123456Z'
                                       ELSE '2026-10-25T00:30:00.123457Z' END))
            ELSE jsonb_build_object('number', k) END,
        CASE WHEN k%30=0 THEN '{"user_ids":["a","b"]}'::jsonb
             WHEN k%10=0 THEN '{"user_ids":["b"]}'::jsonb END
    FROM generate_series($1::int,$2::int) AS k
"""


async def fingerprint(c: asyncpg.Connection) -> int:
    row = await c.fetchrow("""
        SELECT count(*) AS total, count(delivery) AS timers,
               sum(hash_record_extended(p, 0))::text AS digest
        FROM platform_event_log AS p WHERE event_id NOT IN ('1000001','1000002')
    """, timeout=300)
    assert row and row["total"] == 1_000_000 and row["timers"] == 100_000
    digest = row["digest"]
    assert isinstance(digest, str)
    return int(digest)


async def migrate(c: asyncpg.Connection, writer: asyncpg.Connection) -> None:
    async with writer.transaction():
        _ = await writer.execute(INSERT, 1000001, 1000001)
        start = monotonic()
        try:
            _ = await apply_migrations(DIRECTORY, target=TARGET)
        except Exception as exc:
            assert "lock timeout" in str(exc).lower() or "55p03" in str(exc), str(exc)
        else:
            raise AssertionError("Migration crossed an uncommitted insert")
        assert await c.fetchval("SELECT to_regclass($1)::text", INDEX) is None
        print(f"OK blocked DDL rolled back after {monotonic() - start:.3f}s")
    lsn = await c.fetchval("SELECT pg_current_wal_insert_lsn()::text")
    start = monotonic()
    async with asyncio.TaskGroup() as tasks:
        migration = tasks.create_task(apply_migrations(DIRECTORY, target=TARGET))
        async with asyncio.timeout(120):
            while not await c.fetchval("""
                SELECT EXISTS(SELECT FROM pg_locks WHERE relation='platform_event_log'::regclass
                              AND mode='ShareLock' AND granted)
            """):
                assert not migration.done(), "Missed DDL lock, no valid measurement"
                await asyncio.sleep(.01)
            waiting = monotonic()
            insert = tasks.create_task(writer.execute(INSERT, 1000002, 1000002))
            while not await c.fetchval("""
                SELECT EXISTS(SELECT FROM pg_locks WHERE relation='platform_event_log'::regclass
                              AND mode='RowExclusiveLock' AND NOT granted AND pid=$1)
            """, writer.get_server_pid()):
                assert not insert.done(), "Insert did not wait for DDL"
                await asyncio.sleep(.01)
            assert await insert == "INSERT 0 1"
            delay = monotonic() - waiting
    assert migration.result() == [TARGET]
    wal = await c.fetchval("SELECT pg_wal_lsn_diff(pg_current_wal_insert_lsn(), $1::text::pg_lsn)", lsn)
    print(f"OK 0005 + concurrent insert {monotonic()-start:.3f}s, insert {delay:.3f}s, WAL delta {wal} bytes")
    assert await c.fetchval("SELECT indisvalid AND indisready FROM pg_index WHERE indexrelid=$1::text::regclass", INDEX)
    assert await apply_migrations(DIRECTORY) == []


async def measure(url: str) -> None:
    c = await connect(url)
    writer = await connect(url)
    await db.init(default=url, realtime=url)
    try:
        assert (await apply_migrations(DIRECTORY, target="0004_publication_cursor"))[-1] == "0004_publication_cursor"
        for offset in range(0, 1_000_000, 5000):
            assert await c.execute(INSERT, offset, offset + 4999) == "INSERT 0 5000"
            if offset % 100000 == 95000:
                print("Prepared", offset + 5000)
        _ = await c.execute("ANALYZE platform_event_log")
        before = await fingerprint(c)
        await migrate(c, writer)
        assert await c.fetchval("SELECT count(*) FROM platform_event_log") == 1000002
        assert await fingerprint(c) == before
        print("OK 1000000 rows, 100000 timer facts, matching fingerprints, valid index, no pending migrations")
        plan = await c.fetch("EXPLAIN (ANALYZE, BUFFERS) " + TIMER_RECIPIENTS_SQL, "1", "calendar", "1", "50")
        lines = [str(row["QUERY PLAN"]).strip() for row in plan]
        assert any(INDEX in line for line in lines), lines
        for line in lines:
            if INDEX in line or "Execution Time" in line:
                print(line)
        for event, expected in (("30", {"a"}), ("40", set[str]()), ("50", {"b"})):
            assert await PlatformEventLog.timer_recipients_by_revision_desc(
                event_id=event, company_id="1", service="calendar", timer_id="1",
            ) == expected
        print("OK production query: per-recipient order, one microsecond, cancellation wins tie")
    finally:
        await db.close()
        await writer.close()
        await c.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Требуются включённые assert")
    with ExitStack() as stack:
        password = secrets.token_hex(24)
        cid = postgres(stack, password)
        asyncio.run(measure(f"postgresql://postgres:{password}@127.0.0.1:{port(cid, 5432)}/postgres"))
