"""Каталог модели хранит документ провайдера в payload."""

depends_on = "0016_drop_storage"


def upgrade(ctx):
    """raw → payload."""
    ctx.execute("ALTER TABLE ai_models RENAME COLUMN raw TO payload")


def downgrade(ctx):
    """Вернуть колонку raw."""
    ctx.execute("ALTER TABLE ai_models RENAME COLUMN payload TO raw")
