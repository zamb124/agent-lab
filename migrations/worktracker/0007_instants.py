"""Строгие моменты времени в worktracker."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0006_work_item_author_page"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "work_boards": ("created_at", "updated_at"),
        "work_item_comments": ("created_at",),
        "work_items": ("created_at", "updated_at"),
        "work_queues": ("created_at", "updated_at"),
    }, unzoned={
        "work_items": ("due_date",),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
