"""Платежи: таблицы вместо ключей storage payment:/payment_notification:/payment_external:."""

depends_on = "0010_stock_entity_files_catalog"


def upgrade(ctx):
    """Create payment tables and copy KV rows."""
    ctx.create_enum_type('payment_provider_type_enum', [
    'tinkoff',
    'grant',
    'yoomoney'
])
    ctx.create_enum_type('payment_status_enum', [
    'pending',
    'success',
    'failed',
    'cancelled',
    'refunded'
])
    ctx.create_table(
        "payment_transactions",
        fields=[
            {
                'name': 'transaction_id',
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
                'name': 'company_id',
                'column_type': {
                    'kind': 'string'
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
                'name': 'user_id',
                'column_type': {
                    'kind': 'string'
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
                'name': 'amount',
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
                'name': 'status',
                'column_type': {
                    'kind': 'enum',
                    'name': 'payment_status_enum',
                    'values': [
                        'pending',
                        'success',
                        'failed',
                        'cancelled',
                        'refunded'
                    ]
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': "'pending'",
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'payment_provider',
                'column_type': {
                    'kind': 'enum',
                    'name': 'payment_provider_type_enum',
                    'values': [
                        'tinkoff',
                        'grant',
                        'yoomoney'
                    ]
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
                'name': 'external_payment_id',
                'column_type': {
                    'kind': 'string'
                },
                'db_type': None,
                'nullable': True,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'payment_url',
                'column_type': {
                    'kind': 'string'
                },
                'db_type': None,
                'nullable': True,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'created_at',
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
            },
            {
                'name': 'completed_at',
                'column_type': {
                    'kind': 'date_time'
                },
                'db_type': None,
                'nullable': True,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'metadata',
                'column_type': {
                    'kind': 'json'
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
                'name': 'balance_applied',
                'column_type': {
                    'kind': 'boolean'
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': 'FALSE',
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            }
        ],
        indexes=[
            {
                'name': 'payment_transactions_company_id_created_at_idx',
                'fields': [
                    'company_id',
                    'created_at'
                ],
                'unique': False,
                'method': None
            },
            {
                'name': 'payment_transactions_status_created_at_idx',
                'fields': [
                    'status',
                    'created_at'
                ],
                'unique': False,
                'method': None
            },
            {
                'name': 'payment_transactions_company_id_idx',
                'fields': [
                    'company_id'
                ],
                'unique': False,
                'method': None
            },
            {
                'name': 'payment_transactions_status_idx',
                'fields': [
                    'status'
                ],
                'unique': False,
                'method': None
            },
            {
                'name': 'payment_transactions_created_at_idx',
                'fields': [
                    'created_at'
                ],
                'unique': False,
                'method': None
            }
        ],
    )
    ctx.create_table(
        "payment_notifications",
        fields=[
            {
                'name': 'notification_id',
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
                'name': 'provider',
                'column_type': {
                    'kind': 'enum',
                    'name': 'payment_provider_type_enum',
                    'values': [
                        'tinkoff',
                        'grant',
                        'yoomoney'
                    ]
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
                'name': 'transaction_id',
                'column_type': {
                    'kind': 'string'
                },
                'db_type': None,
                'nullable': True,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'external_payment_id',
                'column_type': {
                    'kind': 'string'
                },
                'db_type': None,
                'nullable': True,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'raw_data',
                'column_type': {
                    'kind': 'json_binary'
                },
                'db_type': 'JSONB',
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
                'name': 'processed',
                'column_type': {
                    'kind': 'boolean'
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': 'FALSE',
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'created_at',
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
                'name': 'payment_notifications_transaction_id_idx',
                'fields': [
                    'transaction_id'
                ],
                'unique': False,
                'method': None
            }
        ],
    )
    ctx.create_table(
        "external_payment_claims",
        fields=[
            {
                'name': 'claim_id',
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
                'name': 'payment_provider',
                'column_type': {
                    'kind': 'enum',
                    'name': 'payment_provider_type_enum',
                    'values': [
                        'tinkoff',
                        'grant',
                        'yoomoney'
                    ]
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
                'name': 'external_payment_id',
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
                'name': 'transaction_id',
                'column_type': {
                    'kind': 'string'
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
                'name': 'external_payment_claims_transaction_id_idx',
                'fields': [
                    'transaction_id'
                ],
                'unique': False,
                'method': None
            }
        ],
    )
    ctx.execute(
        """
        INSERT INTO payment_transactions (
                    transaction_id, company_id, user_id, amount, status, payment_provider,
                    external_payment_id, payment_url, created_at, completed_at, metadata, balance_applied
                )
                SELECT
                    value->>'transaction_id',
                    value->>'company_id',
                    value->>'user_id',
                    (value->>'amount')::double precision,
                    (value->>'status')::payment_status_enum,
                    (value->>'payment_provider')::payment_provider_type_enum,
                    NULLIF(value->>'external_payment_id', ''),
                    NULLIF(value->>'payment_url', ''),
                    COALESCE((value->>'created_at')::timestamptz, now()),
                    CASE
                        WHEN value->>'completed_at' IS NULL OR value->>'completed_at' IN ('', 'null') THEN NULL
                        ELSE (value->>'completed_at')::timestamptz
                    END,
                    COALESCE(value->'metadata', '{}'::jsonb),
                    COALESCE((value->>'balance_applied')::boolean, false)
                FROM storage
                WHERE key LIKE 'payment:%';
        """
    )
    ctx.execute(
        """
        INSERT INTO payment_notifications (
                    notification_id, provider, transaction_id, external_payment_id, raw_data, processed, created_at
                )
                SELECT
                    value->>'notification_id',
                    (value->>'provider')::payment_provider_type_enum,
                    NULLIF(value->>'transaction_id', ''),
                    NULLIF(value->>'external_payment_id', ''),
                    COALESCE(value->'raw_data', '{}'::jsonb),
                    COALESCE((value->>'processed')::boolean, false),
                    COALESCE((value->>'created_at')::timestamptz, now())
                FROM storage
                WHERE key LIKE 'payment_notification:%';
        """
    )
    ctx.execute(
        """
        INSERT INTO external_payment_claims (
                    claim_id, payment_provider, external_payment_id, transaction_id
                )
                SELECT
                    substr(key, length('payment_external:') + 1),
                    split_part(substr(key, length('payment_external:') + 1), ':', 1)::payment_provider_type_enum,
                    substr(
                        substr(key, length('payment_external:') + 1),
                        length(split_part(substr(key, length('payment_external:') + 1), ':', 1)) + 2
                    ),
                    value->>'transaction_id'
                FROM storage
                WHERE key LIKE 'payment_external:%';
        """
    )
    ctx.execute(
        """
        DELETE FROM storage
                WHERE key LIKE 'payment:%'
                   OR key LIKE 'payment_notification:%'
                   OR key LIKE 'payment_external:%';
        """
    )


def downgrade(ctx):
    """Drop payment tables."""
    ctx.drop_table("external_payment_claims")
    ctx.drop_table("payment_notifications")
    ctx.drop_table("payment_transactions")
    ctx.drop_enum_type("payment_status_enum")
    ctx.drop_enum_type("payment_provider_type_enum")
