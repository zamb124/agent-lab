"""Курсы валют: съём ЦБ."""

depends_on = "0012_billing_catalogs"


def upgrade(ctx):
    """Create exchange_rates."""
    ctx.create_table(
        "exchange_rates",
        fields=[
            {
                'name': 'rate_id',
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
                'name': 'base_currency',
                'column_type': {
                    'kind': 'string',
                    'length': 3
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 3,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'quote_currency',
                'column_type': {
                    'kind': 'string',
                    'length': 3
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 3,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'rate',
                'column_type': {
                    'kind': 'double'
                },
                'db_type': None,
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
                'name': 'effective_on',
                'column_type': {
                    'kind': 'date'
                },
                'db_type': None,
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
                'name': 'fetched_at',
                'column_type': {
                    'kind': 'date_time'
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            }
        ],
        indexes=[
            {
                'name': 'exchange_rates_base_currency_quote_currency_fetched_at_idx',
                'fields': [
                    'base_currency',
                    'quote_currency',
                    'fetched_at'
                ],
                'unique': False,
                'method': None
            },
            {
                'name': 'exchange_rates_fetched_at_idx',
                'fields': [
                    'fetched_at'
                ],
                'unique': False,
                'method': None
            }
        ],
    )


def downgrade(ctx):
    """Drop exchange_rates."""
    ctx.drop_table("exchange_rates")
