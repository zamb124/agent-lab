"""Идентификатор опубликованной программы ноды."""

depends_on = "0020_client_tool_lease_id"


def upgrade(ctx):
    ctx.add_column(
        "nodes",
        {
            "name": "program_id",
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


def downgrade(ctx):
    ctx.drop_column("nodes", "program_id")
