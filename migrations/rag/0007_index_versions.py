"""Пространство эмбеддингов и второй вектор для подготовки и возврата индекса."""

from oxyde.migrations import MigrationContext

depends_on = "0006_instants"


def upgrade(ctx: MigrationContext) -> None:
    # Rebuilding HNSW in parallel can exceed the container shared memory limit.
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL max_parallel_maintenance_workers = 0")
    ctx.execute("""
        ALTER TABLE vector_documents
        ALTER COLUMN embedding_model TYPE text USING (
            CASE WHEN embedding_model IS NOT NULL THEN json_build_array(
                CASE WHEN metadata #>> '{indexing_runtime,embedding,model_used}' = embedding_model
                     THEN metadata #>> '{indexing_runtime,embedding,provider}' END,
                embedding_model,
                metadata #> '{indexing_runtime,embedding,dimension}',
                metadata #> '{indexing_runtime,embedding,mrl_output_dimension}'
            )::text END
        ),
        ADD COLUMN alternate_embedding vector(1024),
        ADD COLUMN alternate_embedding_space text,
        ADD CONSTRAINT vector_documents_alternate_complete
            CHECK ((alternate_embedding IS NULL) = (alternate_embedding_space IS NULL))
    """)
    ctx.execute("ALTER TABLE vector_documents RENAME COLUMN embedding_model TO embedding_space")
    ctx.execute("ALTER INDEX vector_documents_embedding_model_idx RENAME TO vector_documents_embedding_space_idx")


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Restore a verified snapshot to recover model identifiers without space metadata.")
