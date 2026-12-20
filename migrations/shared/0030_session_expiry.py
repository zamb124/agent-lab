"""Срок сессии сохраняет явное смещение. К локальной дате добавляется смещение миграции."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import UNZONED_OFFSET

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
                SELECT FROM public.auth_sessions WHERE expires_at IS NOT NULL AND (
                    right(expires_at, 6) = '-00:00' OR expires_at !~
                    '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]([.][0-9]{{1,6}})?(Z|[+-]([01][0-9]|2[0-3]):[0-5][0-9])?$'
                )
            ) THEN
                RAISE EXCEPTION 'Unverified session expiry. Recover the original timestamp before upgrade.';
            END IF;
            ALTER TABLE public.auth_sessions ALTER COLUMN expires_at TYPE timestamptz USING
                CASE WHEN expires_at ~ '(Z|[+-][0-9]{{2}}:[0-9]{{2}})$' THEN expires_at::timestamptz
                     ELSE expires_at::timestamp AT TIME ZONE INTERVAL '{UNZONED_OFFSET}' END;
        END $migration$
    """)


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("Restore the verified snapshot to recover original textual offsets.")
