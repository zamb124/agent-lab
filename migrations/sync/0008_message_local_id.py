"""Match accepted messages to the sender's pending drafts after a lost reply."""

from oxyde.migrations import MigrationContext

depends_on = "0007_drop_sync_files_table"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_messages ADD COLUMN local_id VARCHAR(128)")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_messages DROP COLUMN local_id")
