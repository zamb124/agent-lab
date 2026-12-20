"""Строгие моменты времени в shop."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0023_menu_composition"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "shop_categories": ("created_at", "updated_at"),
        "shop_domains": ("created_at", "updated_at"),
        "shop_market_items": ("updated_at",),
        "shop_orders": ("created_at", "status_changed_at", "updated_at"),
        "shop_products": ("created_at", "updated_at"),
        "shop_shops": ("created_at", "deleted_at", "published_at", "updated_at"),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
