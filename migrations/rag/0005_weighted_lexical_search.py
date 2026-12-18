"""Поиск по словам для существующих и новых фрагментов без перезаписи таблицы."""

depends_on = "0004_runet_cosine_hnsw"

LEXICAL_VECTOR = """
    setweight(to_tsvector('russian', coalesce(nullif(metadata->>'page_title', ''),
        nullif(metadata->>'title', ''), document_name, '')), 'A')
    || setweight(to_tsvector('russian', coalesce(metadata->>'heading_trail', '')), 'B')
    || setweight(to_tsvector('russian', coalesce(content, '')), 'D')
"""

INDEX_SQL = f"""
    CREATE INDEX IF NOT EXISTS vector_documents_lexical_gin
    ON vector_documents USING gin (({LEXICAL_VECTOR}))
"""


def upgrade(ctx):
    """PostgreSQL 18 раскрывает виртуальную колонку в выражение при планировании."""
    ctx.execute(INDEX_SQL)
    ctx.execute(f"""
        ALTER TABLE vector_documents
            DROP COLUMN content_tsv,
            ADD COLUMN content_tsv tsvector GENERATED ALWAYS AS ({LEXICAL_VECTOR}) VIRTUAL
    """)


def downgrade(ctx):
    """Вернуть обычную nullable-колонку и её исходный индекс."""
    ctx.execute("DROP INDEX vector_documents_lexical_gin")
    ctx.execute("ALTER TABLE vector_documents DROP COLUMN content_tsv, ADD COLUMN content_tsv tsvector")
    ctx.execute("CREATE INDEX vector_documents_content_tsv_idx ON vector_documents USING gin (content_tsv)")
