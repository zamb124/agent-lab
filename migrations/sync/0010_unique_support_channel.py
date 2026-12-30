"""One managed channel per customer. Stop on duplicates without deleting history."""

from oxyde.migrations import MigrationContext

depends_on = "0009_channel_read_position"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute(
        "CREATE UNIQUE INDEX uq_sync_support_company ON sync_channels (company_id) WHERE channel_type = 'support'"
    )


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("DROP INDEX uq_sync_support_company")
