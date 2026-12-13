"""Separate each local execution lease from previous owners on the same device."""

from oxyde.migrations import MigrationContext

depends_on = "0019_workflow_projection_json_text"


def upgrade(ctx: MigrationContext) -> None:
    ctx.add_column("client_tool_waves", {
        "name": "lease_id",
        "column_type": {"kind": "string", "length": 64},
        "db_type": None,
        "nullable": True,
        "primary_key": False,
        "unique": False,
        "default": None,
        "auto_increment": False,
        "max_length": 64,
        "max_digits": None,
        "decimal_places": None,
    })


def downgrade(ctx: MigrationContext) -> None:
    ctx.drop_column("client_tool_waves", "lease_id")
