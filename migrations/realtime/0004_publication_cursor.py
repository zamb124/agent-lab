"""NULL — публикация завершена. Старые строки не рассылаются повторно."""

from oxyde.migrations import MigrationContext

depends_on = "0003_instants"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.add_column("platform_event_log", {
        "name": "publication_cursor",
        "column_type": {"kind": "big_integer"},
        "db_type": None,
        "nullable": True,
        "primary_key": False,
        "unique": False,
        "default": None,
        "auto_increment": False,
        "max_length": None,
        "max_digits": None,
        "decimal_places": None,
    })
    ctx.execute("""
        CREATE INDEX platform_event_log_pending_publication_idx
        ON platform_event_log (updated_at, event_id)
        WHERE publication_cursor IS NOT NULL
    """)


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("""
            DO $migration$
            BEGIN
                LOCK TABLE platform_event_log IN ACCESS EXCLUSIVE MODE;
                IF EXISTS (SELECT FROM platform_event_log WHERE publication_cursor IS NOT NULL) THEN
                    RAISE EXCEPTION 'Finish pending publications before downgrade';
                END IF;
            END $migration$
        """)
    ctx.drop_column("platform_event_log", "publication_cursor")
