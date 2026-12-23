"""Index only the extra attempts located by the public request ID."""

from oxyde.migrations import MigrationContext

depends_on = "0038_router_model_attempts"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.create_index(
        "router_operations",
        {
            "name": "router_operations_parent_id_idx",
            "fields": ["parent_id"],
            "unique": False,
            "method": None,
            "where": "parent_id IS NOT NULL",
        },
    )


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.drop_index("router_operations", "router_operations_parent_id_idx")
