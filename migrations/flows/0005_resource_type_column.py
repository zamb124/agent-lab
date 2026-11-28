"""Колонка вида ресурса называется resource_type."""

depends_on = "0004_migration"


def upgrade(ctx):
    """type → resource_type."""
    ctx.execute("ALTER TABLE resources RENAME COLUMN type TO resource_type")


def downgrade(ctx):
    """Вернуть колонку type."""
    ctx.execute("ALTER TABLE resources RENAME COLUMN resource_type TO type")
