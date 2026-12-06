"""Время события CRM-сущности для памяти агентов."""

depends_on = "0005_task_payload"


def upgrade(ctx):
    """occurred_start/occurred_end и индекс чтения памяти."""
    ctx.add_column("crm_entities", {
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
    ctx.add_column("crm_entities", {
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
    ctx.create_index("crm_entities", {
    'name': 'crm_entities_memory_occurred_idx',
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
    ctx.drop_index("crm_entities", "crm_entities_memory_occurred_idx")
    ctx.drop_column("crm_entities", "occurred_end")
    ctx.drop_column("crm_entities", "occurred_start")
