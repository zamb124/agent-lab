"""Сохраняем адрес ветки после удаления содержимого первого сообщения."""

from oxyde.migrations import MigrationContext

depends_on = "0015_support_activity"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_messages ADD COLUMN thread_anchor BOOLEAN NOT NULL DEFAULT FALSE")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_messages DROP COLUMN thread_anchor")
