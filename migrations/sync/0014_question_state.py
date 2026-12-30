"""Видимый клиенту статус вопроса, без внутренних атрибутов задачи."""

from oxyde.migrations import MigrationContext

depends_on = "0013_private_support"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_threads ADD COLUMN support_state TEXT, ADD COLUMN support_updated_at TIMESTAMPTZ")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_threads DROP COLUMN support_state, DROP COLUMN support_updated_at")
