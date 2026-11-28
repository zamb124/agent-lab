"""Вид ноды у inline-инструментов в JSON графа называется node_type."""

depends_on = "0007_resource_reference_type"

_KINDS = (
    "('channel', 'code', 'code_agent', 'datasource', 'external_api', 'flow', "
    "'hitl_node', 'llm_node', 'mcp', 'reflection', 'remote_flow', 'resource')"
)


def _create_functions(ctx, source_key: str, target_key: str) -> None:
    ctx.execute(
        "CREATE OR REPLACE FUNCTION pg_temp.platform_node_tools(node jsonb) RETURNS jsonb AS $$ "
        "DECLARE items jsonb; "
        "BEGIN "
        "IF jsonb_typeof(node) <> 'object' OR jsonb_typeof(node->'tools') <> 'array' THEN RETURN node; END IF; "
        "SELECT COALESCE(jsonb_agg(pg_temp.platform_tool_kind(tool) ORDER BY ord), '[]'::jsonb) INTO items "
        "FROM jsonb_array_elements(node->'tools') WITH ORDINALITY AS tool_row(tool, ord); "
        "RETURN jsonb_set(node, '{tools}', items); "
        "END $$ LANGUAGE plpgsql"
    )
    ctx.execute(
        "CREATE OR REPLACE FUNCTION pg_temp.platform_tool_kind(tool jsonb) RETURNS jsonb AS $$ "
        "BEGIN "
        "IF jsonb_typeof(tool) <> 'object' THEN RETURN tool; END IF; "
        f"IF tool->>'{source_key}' IN {_KINDS} AND NOT (tool ? '{target_key}') THEN "
        f"tool := (tool - '{source_key}') || jsonb_build_object('{target_key}', tool->'{source_key}'); "
        "END IF; "
        "RETURN pg_temp.platform_node_tools(tool); "
        "END $$ LANGUAGE plpgsql"
    )


def _rewrite(ctx) -> None:
    ctx.execute(
        "UPDATE nodes SET tools = ("
        "SELECT COALESCE(jsonb_agg(pg_temp.platform_tool_kind(tool) ORDER BY ord), '[]'::jsonb) "
        "FROM jsonb_array_elements(tools) WITH ORDINALITY AS tool_row(tool, ord)"
        ") WHERE jsonb_typeof(tools) = 'array'"
    )
    ctx.execute(
        "UPDATE flows SET nodes = ("
        "SELECT COALESCE(jsonb_object_agg(node_key, pg_temp.platform_node_tools(node_val)), '{}'::jsonb) "
        "FROM jsonb_each(nodes) AS node_row(node_key, node_val)"
        ") WHERE jsonb_typeof(nodes) = 'object'"
    )
    ctx.execute(
        "UPDATE flows SET branches = ("
        "SELECT COALESCE(jsonb_object_agg(branch_key, "
        "CASE WHEN jsonb_typeof(branch_val->'nodes') = 'object' THEN jsonb_set(branch_val, '{nodes}', ("
        "SELECT COALESCE(jsonb_object_agg(node_key, pg_temp.platform_node_tools(node_val)), '{}'::jsonb) "
        "FROM jsonb_each(branch_val->'nodes') AS node_row(node_key, node_val)"
        ")) ELSE branch_val END"
        "), '{}'::jsonb) "
        "FROM jsonb_each(branches) AS branch_row(branch_key, branch_val)"
        ") WHERE jsonb_typeof(branches) = 'object'"
    )


def upgrade(ctx):
    """type → node_type у inline-инструментов нод, включая вложенные tools."""
    _create_functions(ctx, "type", "node_type")
    _rewrite(ctx)


def downgrade(ctx):
    """Вернуть ключ type у inline-инструментов нод."""
    _create_functions(ctx, "node_type", "type")
    _rewrite(ctx)
