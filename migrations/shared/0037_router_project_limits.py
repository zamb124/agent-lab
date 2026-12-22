"""Share Router budgets and BYOK quotas across a project's keys."""

from oxyde.migrations import MigrationContext

depends_on = "0036_api_key_router_policy"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.create_table(
        "router_project_limits",
        fields=[
            {
                "name": "limit_id",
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
                "name": "project_id",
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
                "name": "managed_daily_limit_rub",
                "column_type": {"kind": "decimal"},
                "db_type": "NUMERIC",
                "nullable": True,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "byok_daily_requests",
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
            {
                "name": "updated_by",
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
                "name": "updated_at",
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
                "name": "router_project_limits_company_id_project_id_idx",
                "fields": ["company_id", "project_id"],
                "unique": True,
                "method": None,
            }
        ],
    )
    ctx.create_index(
        "router_operations",
        {
            "name": "router_operations_company_id_project_id_created_at_idx",
            "fields": ["company_id", "project_id", "created_at"],
            "unique": False,
            "method": None,
        },
    )


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.drop_index("router_operations", "router_operations_company_id_project_id_created_at_idx")
    ctx.drop_table("router_project_limits")
