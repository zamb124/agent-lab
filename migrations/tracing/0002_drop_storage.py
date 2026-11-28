"""Таблица storage больше не используется."""

depends_on = "0001_initial"


def upgrade(ctx):
    """Drop storage."""
    ctx.drop_table("storage")


def downgrade(ctx):
    """KV-таблица не восстанавливается."""
    _ = ctx
    raise RuntimeError("storage table is not restored")
