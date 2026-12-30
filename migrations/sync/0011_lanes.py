"""Хранение результатов и событий в транзакции команды."""

from oxyde.migrations import MigrationContext

from core.db.lane_migration import create_lane_tables, drop_lane_tables

depends_on = "0010_unique_support_channel"


def upgrade(ctx: MigrationContext) -> None:
    create_lane_tables(ctx)


def downgrade(ctx: MigrationContext) -> None:
    drop_lane_tables(ctx)
