"""Триумвират скоупов для переменных: scope enum вместо shared_for_execution.

Канон scopes.mdc: user — резолвится только владельцем (created_by), agent —
любым исполнителем компании. Session-скоупа для секретов нет — они не эфемерны.

Миграция семантически точная: agent получают shared-секреты и ВСЕ несекретные
переменные (они и сегодня company-visible в резолве), user — только приватные
секреты владельца. Информации не теряется: shared_for_execution для несекретных
не имел резолв-семантики и до миграции.
"""

depends_on = "0001_initial"

_SCOPE_COLUMN = {
    'name': 'scope',
    'column_type': {
        'kind': 'string',
        'length': 16
    },
    'db_type': None,
    'nullable': True,
    'primary_key': False,
    'unique': False,
    'default': None,
    'auto_increment': False,
    'max_length': 16,
    'max_digits': None,
    'decimal_places': None
}

_SHARED_COLUMN = {
    'name': 'shared_for_execution',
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
    """scope колонка, семантический backfill всех строк, NOT NULL, снос shared_for_execution."""
    for table in _TABLES:
        ctx.add_column(table, dict(_SCOPE_COLUMN))
        ctx.execute(
            f"UPDATE {table} SET scope = CASE "
            f"WHEN shared_for_execution OR NOT secret THEN 'agent' ELSE 'user' END"
        )
        ctx.alter_column(table, "scope", nullable=False)
        ctx.drop_column(table, "shared_for_execution")


def downgrade(ctx):
    """Возврат булева флага; scope=agent для несекретных схлопывается в shared=true, что безвредно: флаг резолв-семантики для них не имел."""
    for table in _TABLES:
        ctx.add_column(table, dict(_SHARED_COLUMN))
        ctx.execute(
            f"UPDATE {table} SET shared_for_execution = (scope = 'agent')"
        )
        ctx.drop_column(table, "scope")
