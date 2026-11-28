"""Цены, правила settlement и пара span/rule на usage."""

depends_on = "0011_payment_tables"


def upgrade(ctx):
    """Create billing catalogs and copy KV documents."""
    ctx.create_table(
        "billing_settlement_rules",
        fields=[
            {
                'name': 'rules_id',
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
                'name': 'document',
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
            }
        ],
        indexes=[
            {
                'name': 'billing_settlement_rules_company_id_idx',
                'fields': [
                    'company_id'
                ],
                'unique': False,
                'method': None
            }
        ],
    )
    ctx.create_table(
        "billing_resource_prices",
        fields=[
            {
                'name': 'price_id',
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
                'default': "''",
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'category',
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
                'name': 'resource_name',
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
            }
        ],
        indexes=[
            {
                'name': 'billing_resource_prices_company_id_category_resource_name_idx',
                'fields': [
                    'company_id',
                    'category',
                    'resource_name'
                ],
                'unique': True,
                'method': None
            },
            {
                'name': 'billing_resource_prices_company_id_idx',
                'fields': [
                    'company_id'
                ],
                'unique': False,
                'method': None
            }
        ],
    )
    ctx.add_column("usage", {
    'name': 'span_id',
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
})
    ctx.add_column("usage", {
    'name': 'rule_id',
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
})
    ctx.create_index("usage", {
    'name': 'usage_span_id_rule_id_idx',
    'fields': [
        'span_id',
        'rule_id'
    ],
    'unique': True,
    'method': None,
    'where': 'span_id IS NOT NULL AND rule_id IS NOT NULL'
})
    ctx.create_index("usage", {
    'name': 'usage_span_id_idx',
    'fields': [
        'span_id'
    ],
    'unique': False,
    'method': None
})
    ctx.execute(
        """
        INSERT INTO billing_resource_prices (price_id, company_id, category, resource_name, amount)
        SELECT ':' || cat.key || ':' || res.key, '', cat.key, res.key, (res.value #>> '{}')::double precision
        FROM storage AS s,
             LATERAL jsonb_each(s.value) AS cat(key, value),
             LATERAL jsonb_each(cat.value) AS res(key, value)
        WHERE s.key = 'billing:resource_base_prices_json'
        """
    )
    ctx.execute(
        """
        INSERT INTO billing_resource_prices (price_id, company_id, category, resource_name, amount)
        SELECT company_id || ':' || cat.key || ':' || res.key, company_id, cat.key, res.key, (res.value #>> '{}')::double precision
        FROM (
            SELECT substring(key from '^billing:company:(.*):resource_base_prices_json$') AS company_id, value
            FROM storage
            WHERE key LIKE 'billing:company:%:resource_base_prices_json'
        ) AS s,
             LATERAL jsonb_each(s.value) AS cat(key, value),
             LATERAL jsonb_each(cat.value) AS res(key, value)
        WHERE s.company_id IS NOT NULL AND s.company_id <> ''
        """
    )
    ctx.execute(
        """
        INSERT INTO billing_settlement_rules (rules_id, company_id, document)
        SELECT 'platform', '', value
        FROM storage
        WHERE key = 'billing:settlement_rules_json'
        """
    )
    ctx.execute(
        """
        INSERT INTO billing_settlement_rules (rules_id, company_id, document)
        SELECT company_id, company_id, value
        FROM (
            SELECT substring(key from '^billing:company:(.*):settlement_rules_json$') AS company_id, value
            FROM storage
            WHERE key LIKE 'billing:company:%:settlement_rules_json'
        ) AS src
        WHERE company_id IS NOT NULL AND company_id <> ''
        """
    )
    ctx.execute(
        """
        DELETE FROM storage
        WHERE key = 'billing:resource_base_prices_json'
           OR key = 'billing:settlement_rules_json'
           OR key LIKE 'billing:company:%:resource_base_prices_json'
           OR key LIKE 'billing:company:%:settlement_rules_json'
           OR key LIKE 'billing:settled:%'
        """
    )


def downgrade(ctx):
    """Drop billing catalogs and usage settlement columns."""
    ctx.drop_index("usage", "usage_span_id_rule_id_idx")
    ctx.drop_index("usage", "usage_span_id_idx")
    ctx.drop_column("usage", "rule_id")
    ctx.drop_column("usage", "span_id")
    ctx.drop_table("billing_resource_prices")
    ctx.drop_table("billing_settlement_rules")
