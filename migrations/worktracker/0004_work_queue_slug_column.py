"""Колонка slug очереди называется work_queue_slug."""

depends_on = "0003_work_queues_slug_unique"


def upgrade(ctx):
    """slug → work_queue_slug. Индекс уникальности следует за колонкой."""
    ctx.execute("ALTER TABLE work_queues RENAME COLUMN slug TO work_queue_slug")
    ctx.execute(
        "ALTER INDEX work_queues_company_id_slug_idx "
        "RENAME TO work_queues_company_id_work_queue_slug_idx"
    )


def downgrade(ctx):
    """Вернуть колонку slug и прежнее имя индекса."""
    ctx.execute(
        "ALTER INDEX work_queues_company_id_work_queue_slug_idx "
        "RENAME TO work_queues_company_id_slug_idx"
    )
    ctx.execute("ALTER TABLE work_queues RENAME COLUMN work_queue_slug TO slug")
