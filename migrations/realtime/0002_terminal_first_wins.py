"""First-terminal-wins: маркер terminal_of_event_id и уникальность одного терминала команды.

Терминал команды (`<base>_succeeded` / `<base>_failed` с causation на команду
`<base>_requested`) верифицируется приложением по base-match с строкой команды и
пишется с `terminal_of_event_id = causation_id`. Индекс гарантирует ровно один
терминал на команду: гонка sweeper-deadline vs поздний реальный исход разрешается
в пользу первого. Доменные push-события с суффиксом `_failed`/`_succeeded`
(например `sync/call/recording_failed`) маркер не получают и индексом не затрагиваются.
"""

depends_on = "0001_initial"


def upgrade(ctx):
    """Колонка-маркер + частичный уникальный индекс."""
    ctx.add_column("platform_event_log", {
        'name': 'terminal_of_event_id',
        'column_type': {
            'kind': 'string',
            'length': 64
        },
        'db_type': None,
        'nullable': True,
        'primary_key': False,
        'unique': False,
        'default': None,
        'auto_increment': False,
        'max_length': 64,
        'max_digits': None,
        'decimal_places': None
    })
    ctx.execute(
        """
        CREATE UNIQUE INDEX platform_event_log_terminal_first_idx
        ON platform_event_log (terminal_of_event_id)
        WHERE terminal_of_event_id IS NOT NULL
        """
    )


def downgrade(ctx):
    """Откат: снять индекс и колонку."""
    ctx.execute("DROP INDEX IF EXISTS platform_event_log_terminal_first_idx")
    ctx.drop_column("platform_event_log", "terminal_of_event_id")
