"""Строгие моменты времени в stock."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0018_create_scan_flow_enum_enum"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "lane_commits": ("created_at", "published_at"),
        "lane_cursors": ("updated_at",),
        "stock_barcodes": ("created_at",),
        "stock_container_types": ("created_at", "updated_at"),
        "stock_decisions": ("applied_at", "created_at"),
        "stock_locations": ("created_at", "last_count_at"),
        "stock_lots": ("alert_at", "best_before_at", "created_at", "expiration_at", "removal_at"),
        "stock_move_lines": ("claimed_at", "created_at", "done_at"),
        "stock_moves": ("created_at", "date", "date_deadline", "done_at"),
        "stock_operation_types": ("created_at", "updated_at"),
        "stock_products": ("created_at", "updated_at"),
        "stock_quants": ("created_at", "in_date", "inventory_counted_at", "removal_at", "updated_at"),
        "stock_reorder_rules": ("created_at", "updated_at"),
        "stock_resource_types": ("created_at", "updated_at"),
        "stock_resources": ("created_at", "logged_in_at", "updated_at"),
        "stock_routes": ("created_at",),
        "stock_storage_types": ("created_at", "updated_at"),
        "stock_transfers": ("created_at", "date_deadline", "scheduled_at", "updated_at"),
        "stock_value_layer_consumptions": ("created_at",),
        "stock_value_layers": ("created_at",),
        "stock_warehouses": ("created_at",),
        "stock_waves": ("created_at", "done_at", "released_at"),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
