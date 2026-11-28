"""Тип и тело блока сообщения совпадают с именами полей."""

depends_on = "0002_message_content_columns"


def upgrade(ctx):
    """type → content_type, data → payload."""
    ctx.execute(
        'ALTER TABLE sync_message_contents RENAME COLUMN "type" TO content_type'
    )
    ctx.execute("ALTER TABLE sync_message_contents RENAME COLUMN data TO payload")


def downgrade(ctx):
    """Вернуть прежние имена колонок."""
    ctx.execute("ALTER TABLE sync_message_contents RENAME COLUMN payload TO data")
    ctx.execute(
        'ALTER TABLE sync_message_contents RENAME COLUMN content_type TO "type"'
    )
