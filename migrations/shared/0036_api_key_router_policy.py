"""Bind application keys to an expiring Router policy."""

from oxyde.migrations import MigrationContext

depends_on = "0035_router_reconciliations"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.add_column(
        "api_keys",
        {
            "name": "router_policy",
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
    """Revert migration."""
    ctx.drop_column("api_keys", "router_policy")
