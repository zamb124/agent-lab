"""Resume verified bank notifications. Historical events stay outside automatic replay."""

from oxyde.migrations import MigrationContext

depends_on = "0063_sber_login"


def upgrade(ctx: MigrationContext) -> None:
    ctx.add_column(
        "payment_notifications",
        {
            "name": "provider_name",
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
        "payment_notifications",
        {
            "name": "next_attempt_at",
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
        "payment_notifications",
        {
            "name": "issue",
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
        "payment_notifications",
        {
            "name": "work_item_id",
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
    ctx.create_index(
        "payment_notifications",
        {
            "name": "payment_notifications_next_attempt_at_notification_id_idx",
            "fields": ["next_attempt_at", "notification_id"],
            "unique": False,
            "method": None,
        },
    )


def downgrade(ctx: MigrationContext) -> None:
    ctx.drop_index(
        "payment_notifications", "payment_notifications_next_attempt_at_notification_id_idx"
    )
    ctx.drop_column("payment_notifications", "work_item_id")
    ctx.drop_column("payment_notifications", "issue")
    ctx.drop_column("payment_notifications", "next_attempt_at")
    ctx.drop_column("payment_notifications", "provider_name")
