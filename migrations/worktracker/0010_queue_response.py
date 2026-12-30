"""Фазы ответа на входящую работу и график очереди."""

from oxyde.migrations import MigrationContext

depends_on = "0009_queue_visibility"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE work_queues ADD COLUMN response_policy JSONB")
    ctx.execute("ALTER TABLE work_items ADD COLUMN response JSONB, ADD COLUMN response_alert_at TIMESTAMPTZ")
    ctx.execute("""
        CREATE INDEX ix_work_items_response_alarm ON work_items (response_alert_at, work_item_id)
        WHERE response_alert_at IS NOT NULL
    """)


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE work_items DROP COLUMN response, DROP COLUMN response_alert_at")
    ctx.execute("ALTER TABLE work_queues DROP COLUMN response_policy")
