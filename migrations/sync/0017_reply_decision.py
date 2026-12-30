"""Проверка повтора команды по исходному действию оператора."""

from oxyde.migrations import MigrationContext

depends_on = "0016_thread_anchor"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_messages ADD COLUMN reply_decision JSONB")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_messages DROP COLUMN reply_decision")
