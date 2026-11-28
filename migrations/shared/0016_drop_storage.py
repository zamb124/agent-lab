"""Таблица storage больше не используется."""

depends_on = "0015_external_authors_mail_attachments"


def upgrade(ctx):
    """Drop storage."""
    ctx.drop_table("storage")


def downgrade(ctx):
    """KV-таблица не восстанавливается."""
    _ = ctx
    raise RuntimeError("storage table is not restored")
