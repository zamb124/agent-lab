"""Параметры публикации программы."""

depends_on = "0022_program_result"


def upgrade(ctx):
    ctx.drop_column("sandbox_guests", "egress_hosts")


def downgrade(ctx):
    ctx.add_column(
        "sandbox_guests",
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
