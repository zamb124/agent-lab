"""Keep built-in tool references as contracts in the catalog and editable graphs."""

from oxyde.migrations import MigrationContext

depends_on = "0023_unify_file_reader"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute(r"""
        CREATE FUNCTION pg_temp.builtin_source(tid text, body text)
        RETURNS boolean LANGUAGE sql IMMUTABLE STRICT AS $$
            SELECT tid ~ '^[a-zA-Z0-9_]+$' AND body = (
                '# platform:tool-capability:' || tid || E'\nasync def ' || tid ||
                E'(args, state):\n    return await tools.call(' || quote_literal(tid) ||
                E', **dict(args))\n'
            )
        $$;
    """)
    ctx.execute("""
        CREATE FUNCTION pg_temp.tool_contracts(items jsonb) RETURNS jsonb LANGUAGE plpgsql AS $$
        DECLARE
            item jsonb;
            result jsonb := '[]';
        BEGIN
            IF jsonb_typeof(items) IS DISTINCT FROM 'array' THEN RETURN items; END IF;
            FOR item IN SELECT value FROM jsonb_array_elements(items) LOOP
                IF item->>'node_type' IS NULL AND item->>'node_id' IS NULL
                   AND coalesce(item->>'code_mode', '') <> 'mcp_tool'
                   AND pg_temp.builtin_source(item->>'tool_id', item->>'code') THEN
                    item := item - 'code';
                END IF;
                IF jsonb_typeof(item->'tools') = 'array' THEN
                    item := jsonb_set(item, '{tools}', pg_temp.tool_contracts(item->'tools'));
                END IF;
                result := result || jsonb_build_array(item);
            END LOOP;
            RETURN result;
        END $$;
    """)
    ctx.execute("""
        CREATE FUNCTION pg_temp.graph_contracts(graph jsonb) RETURNS jsonb LANGUAGE plpgsql AS $$
        DECLARE
            name text;
            node jsonb;
        BEGIN
            IF jsonb_typeof(graph) IS DISTINCT FROM 'object' THEN RETURN graph; END IF;
            FOR name, node IN SELECT key, value FROM jsonb_each(graph) LOOP
                IF jsonb_typeof(node->'tools') = 'array' THEN
                    graph := jsonb_set(graph, ARRAY[name, 'tools'], pg_temp.tool_contracts(node->'tools'));
                END IF;
            END LOOP;
            RETURN graph;
        END $$;
    """)
    ctx.execute("""
        UPDATE tools SET code = NULL
        WHERE coalesce(code_mode::text, '') <> 'mcp_tool' AND pg_temp.builtin_source(tool_id, code)
    """)
    ctx.execute("""
        UPDATE agent_skills SET tool_refs = pg_temp.tool_contracts(tool_refs)
        WHERE tool_refs::text LIKE '%# platform:tool-capability:%'
    """)
    ctx.execute("""
        UPDATE nodes SET tools = pg_temp.tool_contracts(tools)
        WHERE tools::text LIKE '%# platform:tool-capability:%'
    """)
    ctx.execute("""
        UPDATE flows SET nodes = pg_temp.graph_contracts(nodes::jsonb)
        WHERE nodes::text LIKE '%# platform:tool-capability:%'
    """)
    ctx.execute("""
        UPDATE flows SET branches = (
            SELECT jsonb_object_agg(name, CASE WHEN jsonb_typeof(branch->'nodes') = 'object'
                THEN jsonb_set(branch, '{nodes}', pg_temp.graph_contracts(branch->'nodes'))
                ELSE branch END)
            FROM jsonb_each(branches::jsonb) AS entries(name, branch)
        ) WHERE jsonb_typeof(branches::jsonb) = 'object' AND branches::text LIKE '%# platform:tool-capability:%'
    """)
    ctx.execute("DROP FUNCTION pg_temp.graph_contracts(jsonb)")
    ctx.execute("DROP FUNCTION pg_temp.tool_contracts(jsonb)")
    ctx.execute("DROP FUNCTION pg_temp.builtin_source(text, text)")


def downgrade(ctx: MigrationContext) -> None:
    """Contracts carry no source from which to reconstruct generated wrappers."""
    _ = ctx
