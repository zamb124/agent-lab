"""Срок сессии сохраняет явное смещение. К локальной дате добавляется смещение миграции."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import text_instant

depends_on = "0029_instants"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        ctx.alter_column(
            "auth_sessions",
            "expires_at",
            column_type={"kind": "date_time_utc"},
            db_type="TIMESTAMPTZ",
        )
        return
    ctx.execute("SET LOCAL lock_timeout = '2s'")
    invalid, instant = text_instant("expires_at")
    ctx.execute(f"""
        DO $migration$
        DECLARE kind regtype;
        BEGIN
            LOCK TABLE public.auth_sessions IN ACCESS EXCLUSIVE MODE;
            SELECT atttypid INTO STRICT kind FROM pg_attribute
            WHERE attrelid = 'public.auth_sessions'::regclass AND attname = 'expires_at' AND NOT attisdropped;
            IF kind = 'timestamptz'::regtype THEN
                RETURN;
            END IF;
            IF kind NOT IN ('text'::regtype, 'varchar'::regtype) THEN
                RAISE EXCEPTION 'Unexpected auth_sessions.expires_at type %', kind;
            END IF;
            IF EXISTS (
                SELECT FROM public.auth_sessions WHERE expires_at IS NOT NULL AND {invalid}
            ) THEN
                RAISE EXCEPTION 'Unverified session expiry. Recover the original timestamp before upgrade.';
            END IF;
            ALTER TABLE public.auth_sessions ALTER COLUMN expires_at TYPE timestamptz USING {instant};
        END $migration$
    """)


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("Restore the verified snapshot to recover original textual offsets.")
