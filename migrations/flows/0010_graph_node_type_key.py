"""Ключ вида ноды в JSON графа называется node_type — зачистка записей, внесённых после 0006."""

depends_on = "0009_drop_trigger_input_mapping"

_REWRITE_NODES = """
        UPDATE flows
        SET nodes = (
            SELECT COALESCE(jsonb_object_agg(
                node_key,
                CASE
                    WHEN jsonb_typeof(node_value) = 'object'
                         AND node_value ? 'type'
                         AND NOT (node_value ? 'node_type')
                    THEN (node_value - 'type') || jsonb_build_object('node_type', node_value->'type')
                    ELSE node_value
                END
            ), '{}'::jsonb)
            FROM jsonb_each(nodes) AS node_row(node_key, node_value)
        )
        WHERE jsonb_typeof(nodes) = 'object'
"""

_REWRITE_BRANCHES = """
        UPDATE flows
        SET branches = (
            SELECT COALESCE(jsonb_object_agg(
                branch_key,
                CASE
                    WHEN jsonb_typeof(branch_value) = 'object'
                         AND jsonb_typeof(branch_value->'nodes') = 'object'
                    THEN jsonb_set(
                        branch_value,
                        '{nodes}',
                        (
                            SELECT COALESCE(jsonb_object_agg(
                                node_key,
                                CASE
                                    WHEN jsonb_typeof(node_value) = 'object'
                                         AND node_value ? 'type'
                                         AND NOT (node_value ? 'node_type')
                                    THEN (node_value - 'type')
                                         || jsonb_build_object('node_type', node_value->'type')
                                    ELSE node_value
                                END
                            ), '{}'::jsonb)
                            FROM jsonb_each(branch_value->'nodes') AS node_row(node_key, node_value)
                        )
                    )
                    ELSE branch_value
                END
            ), '{}'::jsonb)
            FROM jsonb_each(branches) AS branch_row(branch_key, branch_value)
        )
        WHERE jsonb_typeof(branches) = 'object'
"""


def upgrade(ctx):
    """type → node_type в нодах графа и веток. Конфликт невозможен: оба ключа с разными
    значениями в проде отсутствуют (проверено инвентаризацией), при совпадающих — ключ
    каноничный уже есть, легаси-ключ недопустим строгой схемой и подлежит удалению."""
    ctx.execute(_REWRITE_NODES)
    ctx.execute(_REWRITE_BRANCHES)
    ctx.execute(
        """
        UPDATE flows
        SET nodes = (
            SELECT COALESCE(jsonb_object_agg(
                node_key,
                CASE
                    WHEN jsonb_typeof(node_value) = 'object'
                         AND node_value ? 'type'
                         AND node_value ? 'node_type'
                         AND node_value->>'type' = node_value->>'node_type'
                    THEN node_value - 'type'
                    ELSE node_value
                END
            ), '{}'::jsonb)
            FROM jsonb_each(nodes) AS node_row(node_key, node_value)
        )
        WHERE jsonb_typeof(nodes) = 'object'
        """
    )


def downgrade(ctx):
    """Переименование необратимо: каноничное имя ключа — node_type."""
