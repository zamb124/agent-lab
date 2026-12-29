"""Match read positions to the same order used for paging the root timeline."""

from oxyde.migrations import MigrationContext

depends_on = "0008_message_local_id"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_channel_members ADD COLUMN last_read_message_id VARCHAR(64)")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_channel_members DROP COLUMN last_read_message_id")
