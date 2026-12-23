"""Keep a bounded credential handover on the original Router grant."""

from oxyde.migrations import MigrationContext

depends_on = "0052_free_model"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.add_column(
        "api_keys",
        {
            "name": "previous_hash",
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
    ctx.add_column(
        "api_keys",
        {
            "name": "previous_valid_until",
            "column_type": {"kind": "date_time_utc"},
            "db_type": "TIMESTAMPTZ",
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
        "api_keys",
        {
            "name": "previous_last_used",
            "column_type": {"kind": "date_time_utc"},
            "db_type": "TIMESTAMPTZ",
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
        "router_key_changes",
        {
            "name": "overlap_until",
            "column_type": {"kind": "date_time_utc"},
            "db_type": "TIMESTAMPTZ",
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
    ctx.create_index(
        "api_keys",
        {
            "name": "api_keys_previous_hash_idx",
            "fields": ["previous_hash"],
            "unique": False,
            "method": None,
        },
    )


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.drop_index("api_keys", "api_keys_previous_hash_idx")
    ctx.drop_column("router_key_changes", "overlap_until")
    ctx.drop_column("api_keys", "previous_last_used")
    ctx.drop_column("api_keys", "previous_valid_until")
    ctx.drop_column("api_keys", "previous_hash")
