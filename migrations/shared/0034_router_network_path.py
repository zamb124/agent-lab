"""Persist the opaque egress binding of a Router operation."""

from oxyde.migrations import MigrationContext

depends_on = "0033_router_operations"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.add_column(
        "router_operations",
        {
            "name": "network_path",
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
    ctx.drop_column("router_operations", "network_path")
