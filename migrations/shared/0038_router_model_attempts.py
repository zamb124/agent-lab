"""Associate explicit model attempts with the original public request."""

from oxyde.migrations import MigrationContext

depends_on = "0037_router_project_limits"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.add_column(
        "router_operations",
        {
            "name": "parent_id",
            "column_type": {"kind": "string"},
            "db_type": None,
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
    ctx.drop_column("router_operations", "parent_id")
