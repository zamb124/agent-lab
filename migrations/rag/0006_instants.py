"""Строгие моменты времени в rag."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0005_weighted_lexical_search"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "document_processing_status": ("completed_at", "created_at", "updated_at"),
        "vector_documents": ("created_at", "updated_at"),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
