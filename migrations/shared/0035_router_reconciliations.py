"""Persist one immutable reconciliation per operation and per provider evidence ID."""

from oxyde.migrations import MigrationContext

depends_on = "0034_router_network_path"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.create_table(
        "router_reconciliations",
        fields=[
            {
                "name": "operation_id",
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
                "name": "evidence_digest",
                "column_type": {"kind": "string"},
                "db_type": None,
                "nullable": False,
                "primary_key": False,
                "unique": True,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "authority_id",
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
                "name": "decision",
                "column_type": {"kind": "json_binary"},
                "db_type": "JSONB",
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
                "name": "router_reconciliations_company_id_idx",
                "fields": ["company_id"],
                "unique": False,
                "method": None,
            }
        ],
    )


def downgrade(ctx: MigrationContext) -> None:
    """Revert migration."""
    ctx.drop_table("router_reconciliations")
