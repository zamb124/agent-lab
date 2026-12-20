"""Строгие моменты времени в realtime."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0002_terminal_first_wins"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "platform_event_log": ("created_at", "deadline_at", "updated_at"),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
