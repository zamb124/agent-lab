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
    ctx.execute(
        "CREATE UNIQUE INDEX memory_source_days_source_day ON memory_source_days (source, day)"
    )


def downgrade(ctx):
    """Revert migration."""
    ctx.drop_table("memory_source_days")
