"""Объёмная репетиция 0031 с реальной блокировкой в одноразовой базе."""

import asyncio
import secrets
from contextlib import ExitStack
from time import monotonic

from oxyde import db
from oxyde.migrations import apply_migrations

from .recovery import port, postgres
from .rehearse import connect

DIRECTORY = "migrations/shared"
TARGET = "0031_calendar_receipt"


async def measure(url: str) -> None:
    c = await connect(url)
    await db.init(default=url)
    try:
        assert (await apply_migrations(DIRECTORY, target="0030_session_expiry"))[
            -1
        ] == "0030_session_expiry"
        batch = 5_000
        for offset in range(0, 1_000_000, batch):
            _ = await c.execute(
                """
                INSERT INTO calendar_events
                  (event_id,source,source_id,company_id,kind,title,status,timezone,all_day,
                   start_at,end_at,attendees,external_refs,metadata,created_at,updated_at)
                SELECT k::text,'platform',k::text,'test','meeting','Probe','confirmed','UTC',false,
                       now(),now()+interval '1 hour','[]','[]',
                       jsonb_build_object('keep',k) || CASE k%20
                          WHEN 0 THEN '{"sync_join_reminder_sent_at":"2026-10-25T02:30:00.123456+02:00"}'::jsonb
                          WHEN 1 THEN '{"sync_join_reminder_sent_at":"2026-10-25T02:30:00.123456"}'::jsonb
                          ELSE '{}'::jsonb END,now(),now()
                FROM generate_series($1::int+1,$2::int) AS k
            """,
                offset, offset + batch,
            )
            if (offset + batch) % 100_000 == 0:
                print('Prepared rows', offset + batch)
        print("OK 1000000 calendar events before 0031, 100000 receipts")
        async with c.transaction():
            _ = await c.execute("LOCK TABLE calendar_events IN ACCESS SHARE MODE")
            start = monotonic()
            try:
                _ = await apply_migrations(DIRECTORY, target=TARGET)
            except Exception as exc:
                assert "lock timeout" in str(exc).lower() or "55p03" in str(exc), str(exc)
            else:
                raise AssertionError("0031 crossed active lock")
            assert not await c.fetchval("""
                SELECT EXISTS(SELECT FROM information_schema.columns
                    WHERE table_name='calendar_events' AND column_name='sync_join_reminder_sent_at')
            """)
            print(f"OK lock timeout and rollback in {monotonic() - start:.3f}s")
        lsn = await c.fetchval("SELECT pg_current_wal_insert_lsn()::text")
        start = monotonic()
        assert await apply_migrations(DIRECTORY, target=TARGET) == [TARGET]
        elapsed = monotonic() - start
        wal = await c.fetchval(
            "SELECT pg_wal_lsn_diff(pg_current_wal_insert_lsn(), $1::text::pg_lsn)", lsn
        )
        counts = await c.fetchrow(
            """
            SELECT count(*) AS total, count(sync_join_reminder_sent_at) AS sent, count(*) FILTER (WHERE
                metadata <> jsonb_build_object('keep',event_id::int) OR created_at<>updated_at OR
                sync_join_reminder_sent_at IS DISTINCT FROM CASE event_id::int%20
                    WHEN 0 THEN '2026-10-25T00:30:00.123456Z'::timestamptz
                    WHEN 1 THEN '2026-10-24T23:30:00.123456Z'::timestamptz
                END) AS differences
            FROM calendar_events
        """,
            timeout=300,
        )
        assert counts and (counts['total'], counts['sent'], counts['differences']) == (1_000_000, 100_000, 0), counts
        # Oxyde допускает target только для ещё не применённой миграции.
        following = await apply_migrations(DIRECTORY)
        assert TARGET not in following and await apply_migrations(DIRECTORY) == []
        print("OK following migrations", following)
        print(
            f"OK 0031 {elapsed:.3f}s, cluster WAL delta {wal} bytes, 0 differences, second run empty"
        )
    finally:
        await db.close()
        await c.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Требуются включённые assert")
    with ExitStack() as stack:
        secret = secrets.token_hex(24)
        cid = postgres(stack, secret)
        asyncio.run(measure(f"postgresql://postgres:{secret}@127.0.0.1:{port(cid, 5432)}/postgres"))
