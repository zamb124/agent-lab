"""Schedule missing receipt checks, including completed checkouts from before rollout."""

from oxyde.migrations import MigrationContext

depends_on = "0064_payment_inbox"


def upgrade(ctx: MigrationContext) -> None:
    ctx.add_column(
        "payment_transactions",
        {
            "name": "receipt_check_at",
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
    ctx.execute(
        """
        UPDATE payment_transactions
        SET receipt_check_at = COALESCE(completed_at, created_at) + INTERVAL '15 minutes'
        WHERE payment_provider = 'tinkoff' AND external_payment_id IS NOT NULL
          AND (balance_applied OR status = 'refunded')
          AND metadata->>'order_id' LIKE 'order:%'
        """
    )
    ctx.create_index(
        "payment_transactions",
        {
            "name": "payment_transactions_receipt_check_at_transaction_id_idx",
            "fields": ["receipt_check_at", "transaction_id"],
            "unique": False,
            "method": None,
        },
    )


def downgrade(ctx: MigrationContext) -> None:
    ctx.drop_index(
        "payment_transactions", "payment_transactions_receipt_check_at_transaction_id_idx"
    )
    ctx.drop_column("payment_transactions", "receipt_check_at")
