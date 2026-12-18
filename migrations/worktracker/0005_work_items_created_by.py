"""Ускорить выбор задач по автору без изменения записей и очередей."""

depends_on = "0004_work_queue_slug_column"


def upgrade(ctx):
    """Поддержка фильтра created_by @> в списке и счётчике."""
    ctx.create_index("work_items", {
        "name": "work_items_created_by_idx",
        "fields": ["created_by"],
        "unique": False,
        "method": "gin",
    })


def downgrade(ctx):
    """Убрать индекс авторства."""
    ctx.drop_index("work_items", "work_items_created_by_idx")
