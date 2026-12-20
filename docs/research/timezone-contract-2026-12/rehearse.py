"""Изолированный опыт на чистом PostgreSQL. Адрес существующей БД для записи не принимается."""

import asyncio
import csv
import os
import secrets
import subprocess
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
from asyncpg.exceptions import CheckViolationError, PostgresError
from oxyde import Field, Model, db, execute_raw
from oxyde.migrations import apply_migrations
from pydantic import AwareDatetime, TypeAdapter, ValidationError

from core.calendar.reminders import meeting_reminder
from core.db.instant_migration import postgres_instant_sql
from core.db.instant_reconciliation import RowEvidence, TableEvidence, TimeEvidence, reconcile_table
from core.db.migration_manifest import load_migration_manifest
from core.models.calendar_models import CalendarEvent, CalendarEventSource
from core.types import parse_json_object
from core.utils.time import format_instant
from scripts.testing.instant_schema import QUERY

ROOT = Path(__file__).parent
SAMPLES = (
    ("2026-10-25T02:30:00.123456+02:00", "2026-10-25T00:30:00.123456Z"),
    ("2026-10-25T02:30:00.123456+01:00", "2026-10-25T01:30:00.123456Z"),
    ("2026-12-20T00:10:00+05:45", "2026-12-19T18:25:00Z"),
)


class Clock(Model):
    class Meta:
        is_table: bool = True
        table_name: str = "clock_sample"

    id: int = Field(db_pk=True)
    legacy: datetime
    instant: datetime = Field(db_type="TIMESTAMPTZ")


def docker(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.check_output(["docker", *args], input=data, timeout=90)


async def connect(url: str) -> asyncpg.Connection:
    parsed = urlsplit(url)
    assert parsed.hostname == "127.0.0.1" and parsed.port and parsed.password
    return await asyncpg.connect(
        host=parsed.hostname,
        port=parsed.port,
        user="postgres",
        database=parsed.path[1:],
        password=parsed.password,
        ssl="disable",
        timeout=10,
        command_timeout=60,
    )


async def probe(url: str) -> None:
    c = await connect(url)
    other = await connect(url)
    try:
        _ = await c.execute(
            "CREATE TABLE clock_sample (id int PRIMARY KEY, legacy timestamp, instant timestamptz)"
        )
        await check_time_origins(c)
        await db.init(default=url)
        try:
            for i, (source, expected) in enumerate(SAMPLES, 1):
                value = datetime.fromisoformat(source)
                instant = datetime.fromisoformat(expected)
                _ = await Clock.objects.create(id=i, legacy=value, instant=value)
                row = await Clock.objects.filter(id=i).get()
                raw = TypeAdapter(dict[str, str]).validate_python(
                    (
                        await execute_raw(
                            "SELECT legacy, instant FROM clock_sample WHERE id=$1", [i]
                        )
                    )[0]
                )
                assert row.instant == datetime.fromisoformat(raw["instant"]) == instant
                assert (
                    row.legacy.utcoffset() is None
                    and datetime.fromisoformat(raw["legacy"]) == row.legacy
                )
                print(source, row.legacy.isoformat(), row.instant.isoformat())
        finally:
            await db.close()
        assert await c.fetchval("SELECT count(DISTINCT instant) FROM clock_sample") == len(SAMPLES)
        ddl = "ALTER TABLE clock_sample ALTER COLUMN legacy TYPE timestamptz USING legacy AT TIME ZONE 'UTC'"
        _ = await c.execute("SET lock_timeout = '250ms'; SET TIME ZONE 'Asia/Kathmandu'")
        _ = await other.execute("BEGIN")
        try:
            _ = await other.fetch("SELECT * FROM clock_sample")
            try:
                _ = await c.execute(ddl)
            except PostgresError as exc:
                assert getattr(exc, "sqlstate", None) == "55P03"
            else:
                raise AssertionError("DDL проигнорировал блокировку")
        finally:
            _ = await other.execute("ROLLBACK")
        assert (
            await c.fetchval("SELECT pg_typeof(legacy)::text FROM clock_sample LIMIT 1")
            == "timestamp without time zone"
        )
        _ = await c.execute(ddl)
        for zone in ("UTC", "Asia/Kathmandu", "America/New_York"):
            _ = await c.fetchval("SELECT set_config('TimeZone', $1, false)", zone)
            for i, (_, expected) in enumerate(SAMPLES, 1):
                (record,) = await c.fetch("SELECT legacy, instant FROM clock_sample WHERE id=$1", i)
                assert record["legacy"] == record["instant"] == datetime.fromisoformat(expected)
            print("55P03 + retry OK", zone, len(SAMPLES))
        adapter = TypeAdapter(AwareDatetime)
        for source in ("2026-10-25", "2026-10-25T02:30:00"):
            try:
                _ = adapter.validate_python(source)
            except ValidationError:
                continue
            raise AssertionError(source)
        print("AwareDatetime numeric input", adapter.validate_python(1700000000).isoformat())
    finally:
        await other.close()
        await c.close()


async def check_time_origins(c: asyncpg.Connection) -> None:
    _ = await c.execute("""
        CREATE TABLE public.clock_probe (stamp timestamp);
        CREATE INDEX clock_probe_time ON public.clock_probe (stamp);
        INSERT INTO public.clock_probe VALUES ('2026-10-25T02:30:00.123456');
        CREATE TABLE public.origin_probe(id int PRIMARY KEY, clock timestamp,
            local_value timestamp, precise timestamptz, absent timestamp);
        INSERT INTO public.origin_probe VALUES (1, '2012-06-01 00:15:00.123456',
            '2012-06-01 00:15:00.123456', '2012-06-01 00:15:00.123456+05:45', NULL);
    """)
    statements = tuple(postgres_instant_sql(
        utc={"clock_probe": ("stamp",), "origin_probe": ("clock", "precise")},
        unzoned={"origin_probe": ("local_value", "absent")},
    ))
    for zone in ("America/New_York", "Asia/Kathmandu", "UTC"):
        transaction = c.transaction()
        await transaction.start()
        try:
            physical = "SELECT pg_relation_filenode('public.clock_probe')"
            before = await c.fetchval(physical)
            _ = await c.fetchval("SELECT set_config('TimeZone', $1, true)", zone)
            for query in statements:
                _ = await c.execute(query)
            assert before and await c.fetchval(physical) == before
            assert await c.fetchval("""
                SELECT stamp = '2026-10-25T02:30:00.123456Z'::timestamptz
                   AND pg_typeof(stamp) = 'timestamptz'::regtype FROM clock_probe
            """)
            assert await c.fetchval("""
                SELECT clock = '2012-06-01T00:15:00.123456Z'::timestamptz
                    AND local_value = '2012-05-31T21:15:00.123456Z'::timestamptz
                    AND precise = '2012-05-31T18:30:00.123456Z'::timestamptz
                    AND absent IS NULL AND pg_typeof(absent) = 'timestamptz'::regtype
                FROM origin_probe WHERE id = 1
            """)
            for query in statements:
                _ = await c.execute(query)
            assert await c.fetchval(physical) == before
        finally:
            await transaction.rollback()
    _ = await c.execute("DROP TABLE public.origin_probe, public.clock_probe")
    print("origins: UTC, fixed +03:00, explicit offset, null, 3 session zones, repeat OK, UTC heap unchanged")


async def check_populated(c: asyncpg.Connection) -> None:
    _ = await c.execute("""
        INSERT INTO platform_event_log(event_id, type, company_id, meta, processing_state, created_at, updated_at)
        SELECT id, 'probe','a','{}','received','2026-10-25 02:30:00.123456','2026-10-25 02:30:00.123456'
        FROM unnest(ARRAY['first','second']) AS id
    """)
    rows: list[RowEvidence] = []
    for key, (_, expected) in zip(["first", "second"], SAMPLES[:2], strict=True):
        source = TimeEvidence(
            zone="Europe/Berlin", instant=datetime.fromisoformat(expected), source="original event"
        )
        rows.append(
            RowEvidence(
                key={"event_id": key},
                values={"created_at": source, "updated_at": source, "deadline_at": None},
            )
        )
    proof = TableEvidence(database="platform_realtime", table="platform_event_log", rows=rows)
    _ = await c.execute("SET TIME ZONE 'Asia/Kathmandu'")
    for invalid in (rows[:1], [rows[0], rows[1].model_copy(update={"key": {"event_id": "wrong"}})]):
        try:
            await reconcile_table(c, proof.model_copy(update={"rows": invalid}), apply=True)
        except ValueError as exc:
            assert "differs" in str(exc)
        else:
            raise AssertionError("Missing or wrong keys accepted")
    await reconcile_table(c, proof, apply=False)
    assert (
        await c.fetchval("SELECT pg_typeof(created_at)::text FROM platform_event_log LIMIT 1")
        == "timestamp without time zone"
    )
    await reconcile_table(c, proof, apply=True)
    await reconcile_table(c, proof, apply=True)
    assert (
        await c.fetchval(
            "SELECT count(DISTINCT created_at) FROM platform_event_log WHERE deadline_at IS NULL"
        )
        == 2
    )
    print(
        "populated: protected, wrong keys rejected, dry run rolled back, both folds preserved, repeat OK"
    )


async def check_session_expiry(c: asyncpg.Connection, directory: str) -> None:
    _ = await c.execute("""
        INSERT INTO auth_sessions(session_id, user_id, provider, expires_at, created_at, last_activity, metadata)
        SELECT k, 'probe', 'google', v, now(), now(), '{}'
        FROM (VALUES ('east','2026-01-01T00:00:00+05:45'),
                     ('west','2026-01-01T00:00:00-00:30'),
                     ('first','2026-10-25T02:30:00.123456+02:00'),
                     ('second','2026-10-25T02:30:00.123456+01:00'),
                     ('unknown','2026-10-25T02:30:00'), ('empty',NULL)) AS sample(k,v)
    """)
    for bad in ("2026-10-25", "2026-10-25T02:30:00-00:00", "2026-10-25T02:30:00.1234567Z"):
        _ = await c.execute(
            "UPDATE auth_sessions SET expires_at=$1 WHERE session_id='unknown'", bad
        )
        try:
            _ = await apply_migrations(directory, target="0030_session_expiry")
        except Exception as exc:
            assert "Unverified session expiry" in str(exc), str(exc)
        else:
            raise AssertionError("Invalid session expiry migrated")
    _ = await c.execute("UPDATE auth_sessions SET expires_at='2026-10-25T02:30:00' WHERE session_id='unknown'")
    assert await apply_migrations(directory, target="0030_session_expiry") == ["0030_session_expiry"]
    rows = await c.fetch("SELECT expires_at FROM auth_sessions ORDER BY session_id")
    assert [row["expires_at"] for row in rows] == [
        datetime.fromisoformat("2025-12-31T18:15:00Z"),
        None,
        *(datetime.fromisoformat(ts) for _, ts in SAMPLES[:2]),
        datetime.fromisoformat("2026-10-24T23:30:00Z"),
        datetime.fromisoformat("2026-01-01T00:30:00Z"),
    ]
    print(
        "sessions: local +03:00, rejected invalid offsets and precision, preserved null and both folds"
    )


async def check_receipt_migration(c: asyncpg.Connection, directory: str) -> None:
    _ = await c.execute("""
        INSERT INTO calendar_events
            (event_id,source,source_id,company_id,kind,title,status,timezone,all_day,
             start_at,end_at,attendees,external_refs,metadata,created_at,updated_at)
        SELECT k,'platform',k,'test','meeting','Probe','confirmed','UTC',false,
               now(),now()+interval '1 hour','[]','[]',
               '{"keep":"yes"}'::jsonb || CASE WHEN v IS NULL THEN '{}'::jsonb
                    ELSE jsonb_build_object('sync_join_reminder_sent_at',v) END,now(),now()
        FROM (VALUES ('first','2026-10-25T02:30:00.123456+02:00'),
                     ('second','2026-10-25T02:30:00.123456+01:00'),
                     ('utc','2026-10-25T00:30:00.123456Z'),
                     ('unknown','2026-10-25T02:30:00'), ('empty',NULL)) AS sample(k,v)
    """)
    change = """
        UPDATE calendar_events SET metadata=jsonb_set(metadata, '{sync_join_reminder_sent_at}', $1::jsonb)
        WHERE event_id='unknown'
    """
    for bad in ('null', 'true', '123', '"2026-10-25T02:30:00-00:00"', '"2026-10-25T02:30:00.1234567Z"'):
        _ = await c.execute(change, bad)
        try:
            _ = await apply_migrations(directory, target="0031_calendar_receipt")
        except Exception as exc:
            assert "Unverified calendar reminder receipt" in str(exc), str(exc)
        else:
            raise AssertionError("Invalid reminder receipt migrated")
        assert not await c.fetchval("""
            SELECT EXISTS(SELECT FROM information_schema.columns
            WHERE table_name='calendar_events' AND column_name='sync_join_reminder_sent_at')
        """)
    _ = await c.execute(change, '"2026-10-25T02:30:00"')
    assert await apply_migrations(directory, target="0031_calendar_receipt") == ["0031_calendar_receipt"]
    rows = await c.fetch("""
        SELECT sync_join_reminder_sent_at, metadata = '{"keep":"yes"}'::jsonb AS ok,
               created_at = updated_at AS same_revision
        FROM calendar_events WHERE company_id='test' ORDER BY event_id
    """)
    assert all(row["ok"] and row["same_revision"] for row in rows)
    assert [row["sync_join_reminder_sent_at"] for row in rows] == [
        None, *(datetime.fromisoformat(ts) for _, ts in SAMPLES[:2]),
        datetime.fromisoformat("2026-10-24T23:30:00Z"), datetime.fromisoformat(SAMPLES[0][1]),
    ]
    try:
        _ = await c.execute(change, '"2026-10-25T02:30:00Z"')
    except CheckViolationError as exc:
        assert exc.constraint_name == "calendar_receipt_column_only"
    else:
        raise AssertionError("Duplicate receipt in metadata accepted")
    print("receipt migration: UTC, both folds, local +03:00, absent, rollback x5, JSON duplicate blocked")


async def check_calendar() -> None:
    start = datetime.fromisoformat(SAMPLES[0][1])
    event = CalendarEvent(
        event_id="calendar-probe",
        company_id="company",
        source_id="source",
        source=CalendarEventSource.PLATFORM,
        kind="meeting",
        title="Probe",
        timezone="Europe/Berlin",
        start_at=datetime.fromisoformat(SAMPLES[0][0]),
        end_at=datetime.fromisoformat(SAMPLES[1][0]),
        metadata={"sync_link_token": "probe", "sync_meeting": "1"},
    )
    await CalendarEvent.merge_by_event_id(event)
    assert event.start_at == start
    stored = await CalendarEvent.by_event_id("company", event.event_id)
    assert stored and stored.start_at == start and stored.start_at.tzinfo is UTC
    (pending,) = await CalendarEvent.list_unsent_platform_meeting_reminders_by_start_at_asc(
        window_start=start,
        window_end=stored.end_at,
        limit=1,
    )
    assert pending.start_at == start and pending.start_at.tzinfo is UTC
    notice = meeting_reminder(pending, "/calendar/")
    assert notice.presentation and notice.presentation.countdown_until == start
    assert "start_at" not in notice.data
    assert notice.presentation.model_dump(mode="json")["countdown_until"] == SAMPLES[0][1]
    assert CalendarEvent.model_validate_json(pending.model_dump_json()).start_at == start
    naive = datetime(2026, 10, 25, 2, 30)
    for call in (
        CalendarEvent.objects.filter(event_id=event.event_id).update(start_at=naive),
        CalendarEvent.objects.bulk_update(
            [pending.model_copy(update={"start_at": naive})], ["start_at"]
        ),
    ):
        try:
            _ = await call
        except ValueError:
            continue
        raise AssertionError("Naive update accepted")
    reread = await CalendarEvent.by_event_id("company", event.event_id)
    assert reread and reread.start_at == start
    reread.title = "Edited"
    reread.metadata["revision"] = "two"
    await CalendarEvent.merge_by_event_id(reread)
    assert not await pending.reminder_pending()
    assert not await pending.mark_reminder_sent_if_unchanged()
    edited = await CalendarEvent.by_event_id("company", event.event_id)
    assert edited and edited.title == "Edited" and edited.sync_join_reminder_sent_at is None
    assert await edited.reminder_pending()
    writes = await asyncio.gather(*(edited.mark_reminder_sent_if_unchanged() for _ in range(8)))
    assert sum(writes) == 1
    assert not await edited.reminder_pending()
    assert not await edited.mark_reminder_sent_if_unchanged()
    confirmed = await CalendarEvent.by_event_id("company", event.event_id)
    assert confirmed and confirmed.metadata["revision"] == "two"
    assert confirmed.sync_join_reminder_sent_at == confirmed.updated_at
    assert "sync_join_reminder_sent_at" not in confirmed.metadata
    wire = parse_json_object(confirmed.model_dump_json())
    assert wire["sync_join_reminder_sent_at"] == format_instant(confirmed.updated_at)
    assert not await confirmed.reminder_pending()
    assert not await confirmed.mark_reminder_sent_if_unchanged()
    assert not await CalendarEvent.list_unsent_platform_meeting_reminders_by_start_at_asc(
        window_start=start, window_end=stored.end_at, limit=1
    )
    assert await CalendarEvent.delete_by_company_and_event("company", event.event_id)
    assert not await edited.mark_reminder_sent_if_unchanged()
    assert await CalendarEvent.by_event_id("company", event.event_id) is None
    print("calendar: merge, ORM, raw tick, reminder, JSON, invalid update + bulk blocked")
    print("receipt: UTC, 1/8 concurrent writes, same revision, metadata intact, stale/repeated/deleted writes blocked")


async def check_sandbox_clock(c: asyncpg.Connection, service: str) -> None:
    """Запросы, которые компилирует Rust. В одной транзакции now() неизменен."""
    sql = ROOT.parents[2] / "apps/sandbox/src"
    for zone in ("Asia/Kathmandu", "America/New_York", "Europe/Berlin", "UTC"):
        async with c.transaction():
            _ = await c.fetchval("SELECT set_config('TimeZone', $1, true)", zone)
            if service == "shared":
                guest = """{"sandbox_guest_id":"clock","company_id":"c","branch_id":"b","flow_id":"f",
                    "node_id":"n","catalog_id":"cat","language":"python","invoke_kind":"cli",
                    "invoke_argv":["python"],"build_status":"ready"}"""
                assert await c.execute((sql / "publish_guest.sql").read_text(), guest) == "INSERT 0 1"
                assert await c.fetchval(
                    "SELECT updated_at = now() FROM sandbox_guests WHERE sandbox_guest_id='clock'"
                )
            else:
                _ = await c.execute(
                    (sql / "record_compute.sql").read_text(),
                    zone, "trace", "OK", "company", "user", "default", 1234567, "{}",
                )
                assert await c.fetchval("""
                    SELECT end_time = now() AND end_time - start_time = interval '1.234567 s'
                    FROM spans WHERE span_id = $1
                """, zone)
    print(service, "Sandbox SQL: 4 session zones, original instants preserved")


async def check_chain(
    cid: str, url: str, database: str, snapshot: dict[tuple[str, str], str]
) -> None:
    service = "flows" if database == "platform_agents" else database.removeprefix("platform_")
    directory = str(Path("migrations") / service)
    chain = sorted(path.stem for path in Path(directory).glob("[0-9]*.py"))
    assert chain and database.isidentifier()
    _ = docker("exec", cid, "createdb", "-U", "postgres", database)
    c = await connect(url + database)
    if service == "shared":
        await db.init(default=url + database, shared=url + database)
    else:
        await db.init(default=url + database)
    try:
        step = next((i for i, name in enumerate(chain) if name.endswith("_instants")), None)
        expected = set(snapshot)
        if step is not None:
            previous = await apply_migrations(directory, target=chain[step - 1])
            assert previous == chain[:step]
            before = await c.fetch(QUERY)
            assert {(r["table_name"], r["column_name"]) for r in before} == snapshot.keys(), (
                database
            )
            if service == "realtime":
                await check_populated(c)
            assert await apply_migrations(directory, target=chain[step]) == [chain[step]]
            if service == "shared":
                await check_session_expiry(c, directory)
                expected.add(("auth_sessions", "expires_at"))
                await check_receipt_migration(c, directory)
                expected.add(("calendar_events", "sync_join_reminder_sent_at"))
                step = chain.index("0031_calendar_receipt")
            # Снимок фиксирует исходный перенос. Конечную схему целиком сверяет реестр моделей.
            migrated = await c.fetch(QUERY)
            assert {(r["table_name"], r["column_name"]) for r in migrated} == expected, database
            assert all(r["sql_type"] == "timestamp with time zone" for r in migrated)
            assert await apply_migrations(directory) == chain[step + 1:]
            if service == "realtime":
                assert not await c.fetchval(
                    "SELECT EXISTS(SELECT FROM platform_event_log WHERE publication_cursor IS NOT NULL)"
                )
        else:
            assert await apply_migrations(directory) == chain
        after = await c.fetch(QUERY)
        assert all(r["sql_type"] == "timestamp with time zone" for r in after)
        assert await apply_migrations(directory) == []
        if service in {"tracing", "shared"}:
            await check_sandbox_clock(c, service)
        if service == "shared":
            await check_calendar()
        print(database, len(chain), "migrations,", len(after), "columns, second run empty")
    finally:
        await db.close()
        await c.close()


async def main() -> None:
    if not __debug__:
        raise RuntimeError("Запуск с отключёнными проверками запрещён")
    inventory: dict[str, dict[tuple[str, str], str]] = defaultdict(dict)
    with (ROOT / "columns.csv").open() as f:
        for row in csv.DictReader(f):
            inventory[row["database"]][row["table"], row["column"]] = row["sql_type"]
    assert len(inventory) == 15 and sum(map(len, inventory.values())) == 388
    password = secrets.token_hex(24)
    cid = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "--detach",
            "-p",
            "127.0.0.1::5432",
            "-e",
            "POSTGRES_PASSWORD",
            "agentlab-postgres:local",
        ],
        env={**os.environ, "POSTGRES_PASSWORD": password},
        text=True,
    ).strip()
    try:
        host = docker("port", cid, "5432/tcp").decode().strip()
        assert host.startswith("127.0.0.1:") and host.split(":")[1].isdigit()
        url = f"postgresql://postgres:{password}@{host}/"
        for _ in range(90):
            if (
                subprocess.run(
                    ["docker", "exec", cid, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                    capture_output=True,
                ).returncode
                == 0
            ):
                break
            await asyncio.sleep(1)
        else:
            raise TimeoutError("Postgres")
        await probe(url + "postgres")
        for name in sorted(
            inventory, key=lambda item: (item not in {"platform_realtime", "platform_shared"}, item)
        ):
            snapshot = inventory[name]
            await check_chain(cid, url, name, snapshot)
        # Отдельный процесс регистрирует только модели приложений, без тестовой Clock.
        env = dict(os.environ)
        for entry in load_migration_manifest().services:
            database = "platform_agents" if entry.name == "flows" else f"platform_{entry.name}"
            assert database in inventory
            env["DATABASE__" + entry.database_url_key.upper()] = url + database
        command = [sys.executable, "-m", "scripts.testing.instant_schema"]
        _ = subprocess.run(command, env=env, check=True)
        _ = docker(
            "exec", cid, "psql", "-U", "postgres", "-d", "platform_shared", "-v", "ON_ERROR_STOP=1",
            "-c", "ALTER TABLE auth_sessions ALTER COLUMN expires_at TYPE timestamp USING expires_at AT TIME ZONE 'UTC'",
        )
        drift = subprocess.run(command, env=env, stdout=subprocess.PIPE, text=True)
        print(drift.stdout, end="")
        assert drift.returncode == 1 and "naive_db=1" in drift.stdout and "errors=1" in drift.stdout
        assert "platform_shared.auth_sessions.expires_at timestamp without time zone date_time_utc" in drift.stdout
        print("schema guard: rejected one changed column after a successful upgrade")
    finally:
        _ = docker("stop", cid)


if __name__ == "__main__":
    asyncio.run(main())
