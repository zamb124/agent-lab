"""Тело задачи networkle_tasks называется payload."""

depends_on = "0004_field_column_names"


def upgrade(ctx):
    """data → payload."""
    ctx.execute("ALTER TABLE networkle_tasks RENAME COLUMN data TO payload")


def downgrade(ctx):
    """Вернуть колонку data."""
    ctx.execute("ALTER TABLE networkle_tasks RENAME COLUMN payload TO data")
