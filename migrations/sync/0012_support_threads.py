"""Только новые вопросы направляются в очередь. История остаётся в исходном канале."""

from oxyde.migrations import MigrationContext

depends_on = "0011_lanes"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_threads ADD COLUMN is_support_question BOOLEAN NOT NULL DEFAULT FALSE")
    ctx.execute("ALTER TABLE sync_threads ADD COLUMN registered_at TIMESTAMPTZ")
    ctx.execute("CREATE UNIQUE INDEX uq_support_question_root ON sync_threads(root_message_id) WHERE is_support_question")
    ctx.execute("CREATE INDEX ix_support_pending ON sync_threads(created_at) WHERE is_support_question AND registered_at IS NULL")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_threads DROP COLUMN registered_at")
    ctx.execute("ALTER TABLE sync_threads DROP COLUMN is_support_question")
