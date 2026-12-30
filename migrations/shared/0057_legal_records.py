"""Снимки договоров и журнал юридических действий."""

from oxyde.migrations import MigrationContext

depends_on = "0056_vk_login"


def upgrade(ctx: MigrationContext) -> None:
    ctx.create_table(
        "legal_records",
        fields=[
            {
                'name': 'record_id',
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
                'name': 'actor_id',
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
                'name': 'purpose',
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
                'name': 'subject_id',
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
                'name': 'host',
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
                'name': 'recorded_at',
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
                'name': 'legal_records_actor_id_purpose_recorded_at_idx',
                'fields': [
                    'actor_id',
                    'purpose',
                    'recorded_at'
                ],
                'unique': False,
                'method': None
            },
            {
                'name': 'legal_records_subject_id_purpose_idx',
                'fields': [
                    'subject_id',
                    'purpose'
                ],
                'unique': False,
                'method': None
            }
        ],
    )
    ctx.execute("""
        CREATE FUNCTION legal_records_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'legal_records are immutable';
        END
        $$
    """)
    ctx.execute("""
        CREATE TRIGGER legal_records_no_rewrite BEFORE UPDATE OR DELETE OR TRUNCATE
        ON legal_records FOR EACH STATEMENT EXECUTE FUNCTION legal_records_guard()
    """)


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("Preserve the legal evidence archive")
