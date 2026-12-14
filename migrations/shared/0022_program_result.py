"""Формат результата опубликованной программы."""

depends_on = "0021_sandbox_programs"


def upgrade(ctx):
    ctx.add_column(
        "sandbox_programs",
        {
            "name": "is_function",
            "column_type": {"kind": "boolean"},
            "db_type": None,
            "nullable": False,
            "primary_key": False,
            "unique": False,
            "default": "FALSE",
            "auto_increment": False,
            "max_length": None,
            "max_digits": None,
            "decimal_places": None,
        },
    )


def downgrade(ctx):
    ctx.drop_column("sandbox_programs", "is_function")
