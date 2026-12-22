"""Строгие моменты времени в networkle."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0009_create_memory_feeds_table"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "access_requests": ("created_at", "updated_at"),
        "company_mapping": ("created_at",),
        "networkle_entities": ("created_at", "updated_at"),
        "networkle_suggests": ("created_at", "updated_at"),
        "networkle_tasks": ("completed_at", "created_at", "started_at", "updated_at"),
        "entity_types": ("created_at",),
        "memory_documents": ("attempted_at", "inspected_at"),
        "memory_feeds": ("checked_at",),
        "memory_releases": ("created_at",),
        "memory_source_days": ("checked_at",),
        "namespace_template_types": ("created_at", "updated_at"),
        "namespace_templates": ("created_at", "updated_at"),
        "relationship_types": ("created_at",),
        "relationships": ("created_at", "updated_at"),
    }, unzoned={
        "networkle_entities": ("occurred_end", "occurred_start"),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
