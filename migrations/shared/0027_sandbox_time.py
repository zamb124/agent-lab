"""Единый помесячный учёт времени Sandbox."""

depends_on = "0026_file_page_text"


def upgrade(ctx):
    ctx.create_table(
        "sandbox_months",
        fields=[
            {
                'name': 'sandbox_month_id',
                'column_type': {
                    'kind': 'text'
                },
                'db_type': 'TEXT',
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
                'name': 'elapsed_us',
                'column_type': {
                    'kind': 'big_integer'
                },
                'db_type': 'BIGINT',
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': '0',
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            }
        ],
    )
    ctx.execute("""
        UPDATE billing_settlement_rules AS catalog
        SET document = jsonb_set(document::jsonb, '{rules}', (
            SELECT coalesce(jsonb_agg(rule ORDER BY ord), '[]'::jsonb)
            FROM jsonb_array_elements(catalog.document::jsonb->'rules') WITH ORDINALITY AS entries(rule,ord)
            WHERE rule->>'rule_id' NOT IN (
                'sandbox_guest_start', 'sandbox_guest_session_seconds', 'sandbox_guest_build_seconds', 'sandbox_compute'
            )
        ))::json
        WHERE jsonb_array_length(document::jsonb->'rules') > 0
    """)


def downgrade(ctx):
    ctx.execute("""
        UPDATE billing_settlement_rules AS catalog
        SET document = jsonb_set(document::jsonb, '{rules}', (
            SELECT coalesce(jsonb_agg(rule ORDER BY ord), '[]'::jsonb)
            FROM jsonb_array_elements(catalog.document::jsonb->'rules') WITH ORDINALITY AS entries(rule,ord)
            WHERE rule->>'rule_id' <> 'sandbox_compute'
        ) || (
            SELECT jsonb_agg(jsonb_build_object(
                'rule_id', id, 'priority', priority, 'resource_name', resource,
                'usage_type','agent_execution','quantity_from','attr:platform.billing.quantity',
                'match', jsonb_build_object('operation_name_equals', operation,
                      'attribute_keys_present',jsonb_build_array('platform.billing.quantity'))
            ))
            FROM (VALUES
                ('sandbox_guest_start',40,'guest:start','sandbox.guest.start'),
                ('sandbox_guest_session_seconds',41,'guest:runtime_second','sandbox.guest.session_usage'),
                ('sandbox_guest_build_seconds',42,'guest:build_second','sandbox.guest.build_usage')
            ) AS entries(id,priority,resource,operation)
        ))::json
        WHERE jsonb_array_length(document::jsonb->'rules') > 0
    """)
    ctx.drop_table("sandbox_months")
