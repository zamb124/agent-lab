"""Время события NETWORKLE-сущности для памяти агентов."""

depends_on = "0005_task_payload"


def upgrade(ctx):
    """occurred_start/occurred_end и индекс чтения памяти."""
    ctx.add_column("networkle_entities", {
    'name': 'occurred_start',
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
})
    ctx.add_column("networkle_entities", {
    'name': 'occurred_end',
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
})
    ctx.create_index("networkle_entities", {
    'name': 'networkle_entities_memory_occurred_idx',
    'fields': [
        'company_id',
        'namespace',
        'entity_type',
        'occurred_start'
    ],
    'unique': False,
    'method': None
})


def downgrade(ctx):
    """Убрать колонки времени события."""
    ctx.drop_index("networkle_entities", "networkle_entities_memory_occurred_idx")
    ctx.drop_column("networkle_entities", "occurred_end")
    ctx.drop_column("networkle_entities", "occurred_start")
