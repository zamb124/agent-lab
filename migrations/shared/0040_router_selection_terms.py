"""Record the approved ordered route set and position for explicit model selections."""

from oxyde.migrations import MigrationContext

depends_on = "0039_router_model_attempt_lookup"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    for name, kind in (("selection_digest", "string"), ("model_attempt", "big_integer")):
        ctx.add_column(
            "router_operations",
            {
                "name": name,
                "column_type": {"kind": kind},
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
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.drop_column("router_operations", "model_attempt")
    ctx.drop_column("router_operations", "selection_digest")
