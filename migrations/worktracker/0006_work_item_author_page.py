"""Индекс личного списка по компании, полному автору и порядку выдачи."""

depends_on = "0005_work_items_created_by"


def upgrade(ctx):
    """Сначала построить индекс страницы, затем убрать GIN по автору."""
    ctx.create_index("work_items", {
        "name": "work_items_company_id_created_by_created_at_work_item_id_idx",
        "fields": ["company_id", "created_by", "created_at", "work_item_id"],
        "unique": False,
        "method": "btree",
    })
    ctx.drop_index("work_items", "work_items_created_by_idx")


def downgrade(ctx):
    """Вернуть индекс для проверки вхождения JSONB."""
    ctx.create_index("work_items", {
        "name": "work_items_created_by_idx",
        "fields": ["created_by"],
        "unique": False,
        "method": "gin",
    })
    ctx.drop_index("work_items", "work_items_company_id_created_by_created_at_work_item_id_idx")
