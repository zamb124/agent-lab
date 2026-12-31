"""Schedule acquiring checks without changing historical balances."""

from oxyde.migrations import MigrationContext

depends_on = "0061_pending_proposals"


def upgrade(ctx: MigrationContext) -> None:
    ctx.add_column(
        "payment_transactions",
        {
            "name": "next_check_at",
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
        "payment_transactions",
        {
            "name": "payment_transactions_payment_provider_status_next_check_at_idx",
            "fields": ["payment_provider", "status", "next_check_at"],
            "unique": False,
            "method": None,
        },
    )


def downgrade(ctx: MigrationContext) -> None:
    ctx.drop_index(
        "payment_transactions", "payment_transactions_payment_provider_status_next_check_at_idx"
    )
    ctx.drop_column("payment_transactions", "next_check_at")
