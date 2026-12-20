"""Однократное приведение исторических времён PostgreSQL к timestamptz."""

from collections.abc import Iterator
from typing import LiteralString

from oxyde.migrations import MigrationContext

# Фиксированное смещение без сезонных и исторических изменений Europe/Moscow.
UNZONED_OFFSET = "+03:00"
type Columns = dict[str, tuple[str, ...]]


def text_instant(expression: LiteralString) -> tuple[str, str]:
    """SQL для проверки и переноса текстового значения. Только статические выражения миграций."""
    value = f"({expression})"
    offset = r"[+-]([01][0-9]|2[0-3]):[0-5][0-9]"
    stamp = (
        r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
        + rf"([.][0-9]{{1,6}})?(Z|{offset})?$"
    )
    invalid = f"(right({value}, 6) = '-00:00' OR {value} !~ '{stamp}')"
    instant = f"""CASE
        WHEN {value} ~ '{offset}$' THEN
            left({value}, -6)::timestamp AT TIME ZONE right({value}, 6)::interval
        WHEN right({value}, 1) = 'Z' THEN {value}::timestamptz
        ELSE {value}::timestamp AT TIME ZONE INTERVAL '{UNZONED_OFFSET}' END"""
    return invalid, instant


def migrate_instants(ctx: MigrationContext, *, utc: Columns, unzoned: Columns | None = None) -> None:
    """UTC по контракту записи и локальные даты без известного пояса. Один ALTER на таблицу."""
    if ctx.dialect == "postgres":
        for statement in postgres_instant_sql(utc=utc, unzoned=unzoned):
            ctx.execute(statement)
        return
    for table, fields in _origins(utc, unzoned).items():
        for column in fields:
            ctx.alter_column(table, column, column_type={"kind": "date_time_utc"}, db_type="TIMESTAMPTZ")


def _origins(utc: Columns, unzoned: Columns | None) -> dict[str, dict[str, str]]:
    tables: dict[str, dict[str, str]] = {}
    for group, offset in ((utc, "+00:00"), (unzoned or {}, UNZONED_OFFSET)):
        for table, columns in group.items():
            if not columns or not all(name.isidentifier() for name in (table, *columns)):
                raise ValueError("Invalid instant migration identifiers")
            fields = tables.setdefault(table, {})
            for column in columns:
                if column in fields:
                    raise ValueError(f"Duplicate time origin for {table}.{column}")
                fields[column] = offset
    return tables


def postgres_instant_sql(*, utc: Columns, unzoned: Columns | None = None) -> Iterator[str]:
    tables = _origins(utc, unzoned)
    yield "SET LOCAL lock_timeout = '2s'"
    # Прямое приведение в UTC сохраняет физическую таблицу, включая большие векторные данные.
    yield "SET LOCAL TIME ZONE 'UTC'"
    for table, fields in tables.items():
        values = ", ".join(f"('{column}', '{offset}')" for column, offset in fields.items())
        yield f"""
            DO $migration$
            DECLARE
                col text;
                shift_by text;
                kind regtype;
                clauses text[] := '{{}}';
            BEGIN
                LOCK TABLE public."{table}" IN ACCESS EXCLUSIVE MODE;
                FOR col, shift_by IN VALUES {values} LOOP
                    SELECT atttypid INTO STRICT kind FROM pg_attribute
                    WHERE attrelid = 'public."{table}"'::regclass AND attname = col
                      AND attnum > 0 AND NOT attisdropped;
                    IF kind = 'timestamptz'::regtype THEN
                        CONTINUE;
                    END IF;
                    IF kind <> 'timestamp'::regtype THEN
                        RAISE EXCEPTION 'Unexpected type % for {table}.%', kind, col;
                    END IF;
                    clauses := array_append(clauses,
                        format('ALTER COLUMN %I TYPE timestamptz', col) ||
                        CASE WHEN shift_by = '+00:00' THEN ''
                            ELSE format(' USING %I AT TIME ZONE INTERVAL %L', col, shift_by) END);
                END LOOP;
                IF cardinality(clauses) > 0 THEN
                    EXECUTE 'ALTER TABLE public."{table}" ' || array_to_string(clauses, ', ');
                END IF;
            END $migration$
        """
