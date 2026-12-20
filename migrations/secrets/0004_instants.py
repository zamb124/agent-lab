"""Строгие моменты времени в secrets."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0003_drop_public"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "secret_variable_versions": ("created_at",),
        "secret_variables": ("created_at", "updated_at"),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
