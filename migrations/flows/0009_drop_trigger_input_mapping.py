"""Триггеры flow больше не несут input_mapping — legacy-поле ломает strict-валидацию листинга."""

depends_on = "0008_tool_node_type"

_STRIP = (
    "UPDATE flows SET triggers = ("
    "SELECT jsonb_object_agg(trigger_key, trigger_val - 'input_mapping') "
    "FROM jsonb_each(triggers) AS trigger_row(trigger_key, trigger_val)"
    ") WHERE triggers @? '$.*.input_mapping'"
)


def upgrade(ctx):
    """Удалить мёртвое поле input_mapping из конфигурации триггеров всех flow."""
    ctx.execute(_STRIP)


def downgrade(ctx):
    """Поле мёртвое и везде было пустым объектом — восстанавливать нечего."""
