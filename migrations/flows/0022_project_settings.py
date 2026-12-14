"""Параметры публикации программы."""

depends_on = "0021_node_program"


def upgrade(ctx):
    ctx.drop_column("nodes", "idle_ttl_seconds")
    ctx.drop_column("nodes", "egress_hosts")


def downgrade(ctx):
    ctx.add_column(
        "nodes",
        {
            "name": "idle_ttl_seconds",
            "column_type": {"kind": "big_integer"},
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
    ctx.add_column(
        "nodes",
        {
            "name": "egress_hosts",
            "column_type": {"kind": "array", "item": {"kind": "string"}},
            "db_type": None,
            "nullable": False,
            "primary_key": False,
            "unique": False,
            "default": None,
            "auto_increment": False,
            "max_length": None,
            "max_digits": None,
            "decimal_places": None,
        },
    )
