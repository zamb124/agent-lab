"""Заявки лендинга: таблица lead_requests вместо ключей company:system:request:."""

depends_on = "0013_exchange_rates"


def _string(name: str, *, nullable: bool, length: int | None = None) -> dict[str, object]:
    column_type: dict[str, object] = {"kind": "string"}
    if length is not None:
        column_type["length"] = length
    return {
        "name": name,
        "column_type": column_type,
        "db_type": None,
        "nullable": nullable,
        "primary_key": name == "lead_request_id",
        "unique": False,
        "default": None,
        "auto_increment": False,
        "max_length": length,
        "max_digits": None,
        "decimal_places": None,
    }


def upgrade(ctx):
    """Create lead_requests and copy KV rows."""
    ctx.create_table(
        "lead_requests",
        fields=[
            _string("lead_request_id", nullable=False, length=36),
            _string("contact_name", nullable=False, length=200),
            _string("email", nullable=True, length=320),
            _string("phone", nullable=True, length=64),
            _string("organization_name", nullable=True, length=200),
            _string("comment", nullable=True, length=4000),
            _string("job_title", nullable=True, length=200),
            _string("headcount_range", nullable=False, length=16),
            {
                "name": "interested_products",
                "column_type": {"kind": "json"},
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
                "column_type": {"kind": "date_time"},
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
        ],
        indexes=[
            {
                "name": "lead_requests_created_at_lead_request_id_idx",
                "fields": ["created_at", "lead_request_id"],
                "unique": False,
                "method": None,
            },
            {
                "name": "lead_requests_created_at_idx",
                "fields": ["created_at"],
                "unique": False,
                "method": None,
            },
        ],
    )
    ctx.execute(
        """
        INSERT INTO lead_requests (
            lead_request_id, contact_name, email, phone, organization_name, comment,
            job_title, headcount_range, interested_products, created_at
        )
        SELECT
            value->>'lead_request_id',
            value->>'contact_name',
            NULLIF(value->>'email', ''),
            NULLIF(value->>'phone', ''),
            NULLIF(value->>'organization_name', ''),
            NULLIF(value->>'comment', ''),
            NULLIF(value->>'job_title', ''),
            value->>'headcount_range',
            COALESCE(value->'interested_products', '[]'::jsonb),
            COALESCE((value->>'created_at')::timestamptz, now())
        FROM storage
        WHERE key LIKE 'company:system:request:%';
        """
    )
    ctx.execute("DELETE FROM storage WHERE key LIKE 'company:system:request:%'")


def downgrade(ctx):
    """Drop lead_requests."""
    ctx.drop_table("lead_requests")
