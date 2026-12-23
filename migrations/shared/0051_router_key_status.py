"""Serialize Router pause and resume with admission and retain the administrator journal."""

from oxyde.migrations import MigrationContext

depends_on = "0050_router_key_grants"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.create_table(
        "router_key_changes",
        fields=[
            {
                "name": "change_id",
                "column_type": {"kind": "string"},
                "db_type": None,
                "nullable": False,
                "primary_key": True,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "company_id",
                "column_type": {"kind": "string"},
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
            {
                "name": "key_id",
                "column_type": {"kind": "string"},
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
            {
                "name": "revision",
                "column_type": {"kind": "big_integer"},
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
            {
                "name": "actor_id",
                "column_type": {"kind": "string"},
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
            {
                "name": "action",
                "column_type": {"kind": "string"},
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
            {
                "name": "created_at",
                "column_type": {"kind": "date_time_utc"},
                "db_type": "TIMESTAMPTZ",
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
        ],
        indexes=[
            {
                "name": "router_key_changes_company_id_key_id_revision_idx",
                "fields": ["company_id", "key_id", "revision"],
                "unique": True,
                "method": None,
            }
        ],
    )
    ctx.add_column(
        "api_keys",
        {
            "name": "paused",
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
    ctx.add_column(
        "api_keys",
        {
            "name": "revision",
            "column_type": {"kind": "big_integer"},
            "db_type": None,
            "nullable": False,
            "primary_key": False,
            "unique": False,
            "default": "0",
            "auto_increment": False,
            "max_length": None,
            "max_digits": None,
            "decimal_places": None,
        },
    )


def downgrade(ctx: MigrationContext) -> None:
    _ = ctx
    raise RuntimeError(
        "Removing pause state would reactivate credentials and discard the audit trail."
    )
