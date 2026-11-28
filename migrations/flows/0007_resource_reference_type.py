"""Вид inline-ресурса в JSON графа называется resource_type."""

depends_on = "0006_flow_and_node_type_columns"

_KINDS = "('llm', 'llm_context', 'handoff_context', 'rag', 'files', 'data_table')"


def _rename_map(source_sql: str) -> str:
    """SQL-выражение: объект ресурсов, ключ type вида ресурса → resource_type."""
    return (
        "(SELECT COALESCE(jsonb_object_agg("
        "res_key, "
        "CASE WHEN jsonb_typeof(res_val) = 'object' "
        f"AND res_val->>'type' IN {_KINDS} "
        "AND NOT (res_val ? 'resource_type') "
        "THEN (res_val - 'type') || jsonb_build_object('resource_type', res_val->'type') "
        "ELSE res_val END"
        "), '{}'::jsonb) "
        f"FROM jsonb_each({source_sql}) AS res_row(res_key, res_val))"
    )


def upgrade(ctx):
    """type → resource_type в объектах resources графа."""
    resources = _rename_map("resources")
    ctx.execute(
        "UPDATE flows SET resources = "
        + resources
        + " WHERE jsonb_typeof(resources) = 'object'"
    )
    node_resources = _rename_map("node_val->'resources'")
    ctx.execute(
        "UPDATE flows SET nodes = ("
        "SELECT COALESCE(jsonb_object_agg("
        "node_key, "
        "CASE WHEN jsonb_typeof(node_val) = 'object' "
        "AND jsonb_typeof(node_val->'resources') = 'object' "
        f"THEN jsonb_set(node_val, '{{resources}}', {node_resources}) "
        "ELSE node_val END"
        "), '{}'::jsonb) "
        "FROM jsonb_each(nodes) AS node_row(node_key, node_val)"
        ") WHERE jsonb_typeof(nodes) = 'object'"
    )
    branch_resources = _rename_map("branch_val->'resources'")
    ctx.execute(
        "UPDATE flows SET branches = ("
        "SELECT COALESCE(jsonb_object_agg("
        "branch_key, "
        "CASE WHEN jsonb_typeof(branch_val) = 'object' "
        "AND jsonb_typeof(branch_val->'resources') = 'object' "
        f"THEN jsonb_set(branch_val, '{{resources}}', {branch_resources}) "
        "ELSE branch_val END"
        "), '{}'::jsonb) "
        "FROM jsonb_each(branches) AS branch_row(branch_key, branch_val)"
        ") WHERE jsonb_typeof(branches) = 'object'"
    )


def downgrade(ctx):
    """Вернуть ключ type у inline-ресурсов."""
    ctx.execute(
        "UPDATE flows SET resources = ("
        "SELECT COALESCE(jsonb_object_agg("
        "res_key, "
        "CASE WHEN jsonb_typeof(res_val) = 'object' "
        f"AND res_val->>'resource_type' IN {_KINDS} "
        "THEN (res_val - 'resource_type') || jsonb_build_object('type', res_val->'resource_type') "
        "ELSE res_val END"
        "), '{}'::jsonb) "
        "FROM jsonb_each(resources) AS res_row(res_key, res_val)"
        ") WHERE jsonb_typeof(resources) = 'object'"
    )
