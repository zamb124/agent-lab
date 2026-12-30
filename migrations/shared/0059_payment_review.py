"""Give partial bank returns a separate state until reconciliation."""

from oxyde.migrations import MigrationContext

depends_on = "0058_legal_record_content"


def upgrade(ctx: MigrationContext) -> None:
    ctx.add_enum_value(
        'payment_status_enum', 'review',
        fields=[
                   {
                       'table': 'payment_transactions',
                       'field': {
                           'name': 'status',
                           'column_type': {
                               'kind': 'enum',
                               'name': 'payment_status_enum',
                               'values': [
                                   'pending',
                                   'success',
                                   'failed',
                                   'cancelled',
                                   'refunded',
                                   'review'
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
                       }
                   }
               ],
    )
