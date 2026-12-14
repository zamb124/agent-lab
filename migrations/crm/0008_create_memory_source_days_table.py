"""Auto-generated migration.

Created: 2026-12-14 12:05:21
"""

depends_on = "0007_create_memory_releases_table"


def upgrade(ctx):
    """Apply migration."""
    ctx.create_table(
        "memory_source_days",
        fields=[
            {
                'name': 'snapshot_id',
                'column_type': {
                    'kind': 'string',
                    'length': 160
                },
                'db_type': None,
                'nullable': False,
                'primary_key': True,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 160,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'source',
                'column_type': {
                    'kind': 'string',
                    'length': 100
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 100,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'day',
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
                'name': 'catalog',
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
                'name': 'checked_at',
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
    )
    ctx.drop_index("relationships", "relationships_company_id_namespace_source_entity_id_target_entity_id_relationship_type_idx")
    ctx.add_column("access_requests", {
    'name': 'access_request_id',
    'column_type': {
        'kind': 'string',
        'length': 100
    },
    'db_type': None,
    'nullable': False,
    'primary_key': True,
    'unique': False,
    'default': None,
    'auto_increment': False,
    'max_length': 100,
    'max_digits': None,
    'decimal_places': None
})
    ctx.drop_column("access_requests", "request_id")
    ctx.add_column("crm_suggests", {
    'name': 'suggest_id',
    'column_type': {
        'kind': 'string',
        'length': 100
    },
    'db_type': None,
    'nullable': False,
    'primary_key': True,
    'unique': False,
    'default': None,
    'auto_increment': False,
    'max_length': 100,
    'max_digits': None,
    'decimal_places': None
})
    ctx.drop_column("crm_suggests", "id")
    ctx.add_column("crm_tasks", {
    'name': 'payload',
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
})
    ctx.drop_column("crm_tasks", "data")


def downgrade(ctx):
    """Revert migration."""
    ctx.add_column("crm_tasks", {
    'name': 'data',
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
})
    ctx.drop_column("crm_tasks", "payload")
    ctx.add_column("crm_suggests", {
    'name': 'id',
    'column_type': {
        'kind': 'string',
        'length': 100
    },
    'db_type': None,
    'nullable': False,
    'primary_key': True,
    'unique': False,
    'default': None,
    'auto_increment': False,
    'max_length': 100,
    'max_digits': None,
    'decimal_places': None
})
    ctx.drop_column("crm_suggests", "suggest_id")
    ctx.add_column("access_requests", {
    'name': 'request_id',
    'column_type': {
        'kind': 'string',
        'length': 100
    },
    'db_type': None,
    'nullable': False,
    'primary_key': True,
    'unique': False,
    'default': None,
    'auto_increment': False,
    'max_length': 100,
    'max_digits': None,
    'decimal_places': None
})
    ctx.drop_column("access_requests", "access_request_id")
    ctx.create_index("relationships", {
    'name': 'relationships_company_id_namespace_source_entity_id_target_entity_id_relationship_type_idx',
    'fields': [
        'company_id',
        'namespace',
        'source_entity_id',
        'target_entity_id',
        'relationship_type'
    ],
    'unique': True,
    'method': None
})
    ctx.drop_table("memory_source_days")
