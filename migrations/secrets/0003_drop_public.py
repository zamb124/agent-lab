"""Полное удаление мёртвого public-флага переменных.

Secrets/PlatformVariable public не имел consumer'ов и не управлял никакой
access/visibility семантикой. A2A agent-card exposure — отдельная честная
семантика FlowVariableConfig.public в flow config; она не хранится в ledger
secret_variables и не требует этого поля.

Поле удаляется из актуальной таблицы и append-only версий одной миграцией:
replay старых версий после миграции не нуждается в мёртвом измерении.
"""

depends_on = "0002_variable_scope"

_PUBLIC_COLUMN = {
    'name': 'public',
    'column_type': {
        'kind': 'boolean'
    },
    'db_type': None,
    'nullable': False,
    'primary_key': False,
    'unique': False,
    'default': False,
    'auto_increment': False,
    'max_length': None,
    'max_digits': None,
    'decimal_places': None
}

_TABLES = ("secret_variables", "secret_variable_versions")


def upgrade(ctx):
    for table in _TABLES:
        ctx.drop_column(table, "public")


def downgrade(ctx):
    # Исторические значения мёртвого флага не восстанавливаются: поле не несло
    # исполняемой семантики. Downgrade возвращает только форму схемы для совместимости
    # rollback-цепочки, все строки получают false.
    for table in _TABLES:
        ctx.add_column(table, dict(_PUBLIC_COLUMN))
