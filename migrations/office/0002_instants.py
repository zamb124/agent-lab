"""Строгие моменты времени в office."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0001_initial"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "document_links": ("created_at", "updated_at"),
        "office_document_events": ("created_at",),
        "office_document_revisions": ("created_at",),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
