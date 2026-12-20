"""Очередь запросов на удаление аккаунта без связи с таблицей пользователей."""

from oxyde.migrations import MigrationContext

depends_on = "0031_calendar_receipt"


def upgrade(ctx: MigrationContext) -> None:
    ctx.create_table(
        "account_deletion_requests",
        fields=[
            {
                "name": "request_id",
                "column_type": {"kind": "string", "length": 36},
                "db_type": None,
                "nullable": False,
                "primary_key": True,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": 36,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "email",
                "column_type": {"kind": "string", "length": 320},
                "db_type": None,
                "nullable": False,
                "primary_key": False,
                "unique": True,
                "default": None,
                "auto_increment": False,
                "max_length": 320,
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
                "name": "account_deletion_requests_created_at_idx",
                "fields": ["created_at"],
                "unique": False,
                "method": None,
            }
        ],
    )


def downgrade(ctx: MigrationContext) -> None:
    ctx.drop_table("account_deletion_requests")
