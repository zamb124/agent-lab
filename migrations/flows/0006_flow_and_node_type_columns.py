"""Колонки вида flow и ноды называются flow_type и node_type."""

depends_on = "0005_resource_type_column"


def upgrade(ctx):
    """type → flow_type / node_type, и ключ ноды в JSON графа."""
    ctx.execute('ALTER TABLE flows RENAME COLUMN "type" TO flow_type')
    ctx.execute('ALTER TABLE nodes RENAME COLUMN "type" TO node_type')
    ctx.execute(
        """
        UPDATE flows
        SET nodes = (
            SELECT COALESCE(jsonb_object_agg(
                node_key,
                CASE
                    WHEN jsonb_typeof(node_value) = 'object' AND node_value ? 'type'
                    THEN (node_value - 'type') || jsonb_build_object('node_type', node_value->'type')
                    ELSE node_value
                END
            ), '{}'::jsonb)
            FROM jsonb_each(nodes) AS node_row(node_key, node_value)
        )
        WHERE jsonb_typeof(nodes) = 'object'
        """
    )
    ctx.execute(
        """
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
                                    WHEN jsonb_typeof(node_value) = 'object' AND node_value ? 'type'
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
    )


def downgrade(ctx):
    """Вернуть колонки type и ключ type в JSON графа."""
    ctx.execute(
        """
        UPDATE flows
        SET nodes = (
            SELECT COALESCE(jsonb_object_agg(
                node_key,
                CASE
                    WHEN jsonb_typeof(node_value) = 'object' AND node_value ? 'node_type'
                    THEN (node_value - 'node_type') || jsonb_build_object('type', node_value->'node_type')
                    ELSE node_value
                END
            ), '{}'::jsonb)
            FROM jsonb_each(nodes) AS node_row(node_key, node_value)
        )
        WHERE jsonb_typeof(nodes) = 'object'
        """
    )
    ctx.execute(
        """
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
                                    WHEN jsonb_typeof(node_value) = 'object' AND node_value ? 'node_type'
                                    THEN (node_value - 'node_type')
                                         || jsonb_build_object('type', node_value->'node_type')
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
    )
    ctx.execute('ALTER TABLE nodes RENAME COLUMN node_type TO "type"')
    ctx.execute('ALTER TABLE flows RENAME COLUMN flow_type TO "type"')
