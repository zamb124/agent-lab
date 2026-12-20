"""Единственный источник отметки планировщика — колонка timestamptz."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import text_instant

depends_on = "0030_session_expiry"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.add_column(
        "calendar_events",
        {
            "name": "sync_join_reminder_sent_at",
            "column_type": {"kind": "date_time_utc"},
            "db_type": "TIMESTAMPTZ",
            "nullable": True,
            "primary_key": False,
            "unique": False,
            "default": None,
            "auto_increment": False,
            "max_length": None,
            "max_digits": None,
            "decimal_places": None,
        },
    )
    if ctx.dialect != "postgres":
        return
    invalid, instant = text_instant("metadata->>'sync_join_reminder_sent_at'")
    ctx.execute(f"""
        DO $migration$
        BEGIN
            IF EXISTS (
                SELECT FROM public.calendar_events
                WHERE jsonb_exists(metadata, 'sync_join_reminder_sent_at') AND (
                    jsonb_typeof(metadata->'sync_join_reminder_sent_at') <> 'string'
                    OR {invalid}
                )
            ) THEN
                RAISE EXCEPTION 'Unverified calendar reminder receipt. Recover the timestamp before upgrade.';
            END IF;
            UPDATE public.calendar_events
            SET sync_join_reminder_sent_at = {instant},
                metadata = metadata - 'sync_join_reminder_sent_at'
            WHERE jsonb_exists(metadata, 'sync_join_reminder_sent_at');
            ALTER TABLE public.calendar_events ADD CONSTRAINT calendar_receipt_column_only
                CHECK (NOT jsonb_exists(metadata, 'sync_join_reminder_sent_at'));
        END $migration$
    """)


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("Restore the verified snapshot to recover original textual offsets.")
