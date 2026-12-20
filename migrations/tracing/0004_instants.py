"""Строгие моменты времени в tracing."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0003_sandbox_guest_operations"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "spans": ("end_time", "start_time"),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
