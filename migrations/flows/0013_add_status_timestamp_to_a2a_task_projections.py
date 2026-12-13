"""Auto-generated migration.

Created: 2026-12-13 17:59:46
"""

depends_on = "0012_client_tool_waves"


def upgrade(ctx):
    """Apply migration."""
    ctx.add_column("a2a_task_projections", {
    'name': 'status_timestamp',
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
    ctx.execute(
        "UPDATE a2a_task_projections "
        "SET status_timestamp = (task_json #>> '{status,timestamp}')::timestamptz AT TIME ZONE 'UTC' "
        "WHERE task_json #>> '{status,timestamp}' IS NOT NULL"
    )
    ctx.create_index("a2a_task_projections", {
    'name': 'a2a_task_projections_company_id_flow_id_status_timestamp_idx',
    'fields': [
        'company_id',
        'flow_id',
        'status_timestamp'
    ],
    'unique': False,
    'method': None
})


def downgrade(ctx):
    """Revert migration."""
    ctx.drop_index("a2a_task_projections", "a2a_task_projections_company_id_flow_id_status_timestamp_idx")
    ctx.drop_column("a2a_task_projections", "status_timestamp")
