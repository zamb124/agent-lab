"""Preserve the confirmed model version and chosen provider on each admitted attempt."""

from oxyde.migrations import MigrationContext

depends_on = "0053_router_key_rotation"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.add_column(
        "router_operations",
        {
            "name": "model_selection",
            "column_type": {"kind": "json_binary"},
            "db_type": "JSONB",
            "nullable": True,
            "primary_key": False,
            "unique": False,
            "default": None,
            "auto_increment": False,
            "max_length": None,
            "max_digits": None,
            "decimal_places": None,
        },
    )


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.drop_column("router_operations", "model_selection")
