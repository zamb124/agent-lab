"""Строгие моменты времени в wiki."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0001_initial"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "wiki_comments": ("created_at", "resolved_at", "updated_at"),
        "wiki_page_links": ("created_at",),
        "wiki_pages": ("created_at", "deleted_at", "published_at", "updated_at"),
        "wiki_revisions": ("created_at",),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
