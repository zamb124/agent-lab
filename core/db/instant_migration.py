"""Однократное приведение исторических времён PostgreSQL к timestamptz."""

from oxyde.migrations import MigrationContext

# Фиксированное смещение без сезонных и исторических изменений Europe/Moscow.
UNZONED_OFFSET = "+03:00"
type Columns = dict[str, tuple[str, ...]]


def migrate_instants(ctx: MigrationContext, *, utc: Columns, unzoned: Columns | None = None) -> None:
    """UTC по контракту записи и локальные даты без известного пояса. Один ALTER на таблицу."""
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

    if ctx.dialect != "postgres":
        for table, fields in tables.items():
            for column in fields:
                ctx.alter_column(table, column, column_type={"kind": "date_time_utc"}, db_type="TIMESTAMPTZ")
        return

    ctx.execute("SET LOCAL lock_timeout = '2s'")
    for table, fields in tables.items():
        values = ", ".join(f"('{column}', '{offset}')" for column, offset in fields.items())
        ctx.execute(f"""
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
                    clauses := array_append(clauses, format(
                        'ALTER COLUMN %I TYPE timestamptz USING %I AT TIME ZONE INTERVAL %L', col, col, shift_by));
                END LOOP;
                IF cardinality(clauses) > 0 THEN
                    EXECUTE 'ALTER TABLE public."{table}" ' || array_to_string(clauses, ', ');
                END IF;
            END $migration$
        """)
