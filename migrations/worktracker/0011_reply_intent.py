"""Незавершённое действие по источнику можно восстановить по квитанции Sync."""

from oxyde.migrations import MigrationContext

depends_on = "0010_queue_response"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE work_items ADD COLUMN reply_intent JSONB")
    ctx.execute("""
        CREATE INDEX ix_work_items_pending_reply ON work_items (updated_at, work_item_id)
        WHERE reply_intent IS NOT NULL
    """)


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE work_items DROP COLUMN reply_intent")
