"""Индекс поиска по косинусному расстоянию только для публичного Рунета."""

depends_on = "0003_namespace_document_status"

INDEX_SQL = """
    CREATE INDEX IF NOT EXISTS vector_documents_runet_cosine_hnsw
    ON vector_documents USING hnsw (embedding vector_cosine_ops)
    WHERE namespace_id = 'runet:platform' AND embedding IS NOT NULL
"""


def upgrade(ctx):
    """На заполненной базе предварительно строим индекс без блокировки записи."""
    ctx.execute(INDEX_SQL)


def downgrade(ctx):
    ctx.execute("DROP INDEX IF EXISTS vector_documents_runet_cosine_hnsw")
