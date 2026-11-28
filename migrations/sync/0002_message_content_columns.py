"""Колонки содержимого сообщения совпадают с именами полей."""

depends_on = "0001_initial"


def upgrade(ctx):
    """order → order_index, id → content_id."""
    ctx.execute(
        'ALTER TABLE sync_message_contents RENAME COLUMN "order" TO order_index'
    )
    ctx.execute("ALTER TABLE sync_message_contents RENAME COLUMN id TO content_id")


def downgrade(ctx):
    """Вернуть прежние имена колонок."""
    ctx.execute("ALTER TABLE sync_message_contents RENAME COLUMN content_id TO id")
    ctx.execute(
        'ALTER TABLE sync_message_contents RENAME COLUMN order_index TO "order"'
    )
