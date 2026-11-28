"""Ключ чанка vector_documents называется vector_document_id."""

depends_on = "0001_initial"


def upgrade(ctx):
    """id → vector_document_id."""
    ctx.execute("ALTER TABLE vector_documents RENAME COLUMN id TO vector_document_id")


def downgrade(ctx):
    """Вернуть колонку id."""
    ctx.execute("ALTER TABLE vector_documents RENAME COLUMN vector_document_id TO id")
