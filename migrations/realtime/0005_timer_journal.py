"""Поиск актуального состояния таймера по существующему журналу уведомлений."""

from oxyde.migrations import MigrationContext

depends_on = "0004_publication_cursor"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.execute("""
        CREATE INDEX platform_event_log_timer_idx
        ON platform_event_log (company_id, (payload->>'service'), (payload#>>'{presentation,timer_id}'))
        WHERE type LIKE 'notify/%' AND payload#>>'{presentation,timer_revision}' IS NOT NULL
    """)


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("DROP INDEX platform_event_log_timer_idx")
