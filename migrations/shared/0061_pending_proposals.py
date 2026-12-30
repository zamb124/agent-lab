"""Keep unconfirmed proposals out of the evidence archive."""

from oxyde.migrations import MigrationContext

depends_on = "0060_invoice_payments"


def upgrade(ctx: MigrationContext) -> None:
    ctx.create_table(
        "pending_proposals",
        fields=[
            {
                'name': 'proposal_id',
                'column_type': {
                    'kind': 'string'
                },
                'db_type': None,
                'nullable': False,
                'primary_key': True,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'expires_at',
                'column_type': {
                    'kind': 'date_time_utc'
                },
                'db_type': 'TIMESTAMPTZ',
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'body',
                'column_type': {
                    'kind': 'text'
                },
                'db_type': 'TEXT',
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'digest',
                'column_type': {
                    'kind': 'string',
                    'length': 64
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 64,
                'max_digits': None,
                'decimal_places': None
            }
        ],
        indexes=[
            {
                'name': 'pending_proposals_expires_at_idx',
                'fields': [
                    'expires_at'
                ],
                'unique': False,
                'method': None
            }
        ],
    )
    ctx.execute("""
        CREATE TRIGGER pending_proposals_no_rewrite BEFORE UPDATE ON pending_proposals
        FOR EACH STATEMENT EXECUTE FUNCTION legal_records_guard()
    """)


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("Wait for active proposals to expire before removing their storage")
