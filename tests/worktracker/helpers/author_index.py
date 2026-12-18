"""Фактическая конфигурация индекса авторства для проверки схемы и замера HTTP."""

from oxyde import execute_raw

from core.types import require_json_object


async def author_index_definition() -> str:
    """Один пригодный индекс. Два одновременно исказили бы сравнение до и после миграции."""
    rows = await execute_raw(
        """
        SELECT pg_get_indexdef(indexrelid) AS definition, indisvalid AND indisready AS usable
        FROM pg_index
        WHERE indrelid = 'public.work_items'::regclass AND pg_get_indexdef(indexrelid) LIKE '%created_by%'
        """, [], using="worktracker",
    )
    assert len(rows) == 1, rows
    row = require_json_object(rows[0], "work_items.created_by")
    definition = row["definition"]
    assert row["usable"] is True and isinstance(definition, str), row
    return definition
