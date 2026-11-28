"""Вид канала в sync_channels называется channel_type."""

depends_on = "0003_message_content_payload"


def upgrade(ctx):
    """type → channel_type."""
    ctx.execute('ALTER TABLE sync_channels RENAME COLUMN "type" TO channel_type')


def downgrade(ctx):
    """Вернуть колонку type."""
    ctx.execute('ALTER TABLE sync_channels RENAME COLUMN channel_type TO "type"')
