"""Move references to the retired Documents reader in editable graphs and skills.

Published history, raw code, conversation data and user-authored text are immutable here.
"""

from oxyde.migrations import MigrationContext

depends_on = "0022_project_settings"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("""
        CREATE FUNCTION pg_temp.file_tools(items jsonb) RETURNS jsonb LANGUAGE plpgsql AS $$
        DECLARE
            item jsonb;
            result jsonb := '[]';
            has_reader boolean;
        BEGIN
            IF jsonb_typeof(items) IS DISTINCT FROM 'array' THEN RETURN items; END IF;
            has_reader := items @> '["read_file"]' OR items @> '[{"tool_id":"read_file"}]';
            FOR item IN SELECT value FROM jsonb_array_elements(items) LOOP
                IF item = '"documents_read"' OR (
                    item->>'tool_id' = 'documents_read'
                    AND coalesce(item->>'code', '') = ''
                    AND coalesce(item->>'code_mode', '') <> 'mcp_tool'
                    AND NOT (item ? 'node_id')
                ) THEN
                    IF has_reader THEN CONTINUE; END IF;
                    has_reader := true;
                    IF jsonb_typeof(item) = 'string' THEN
                        item := '"read_file"';
                    ELSE
                        item := jsonb_set(item - 'parameters_schema', '{tool_id}', '"read_file"');
                        IF item->>'tool_row_id' LIKE '%:documents_read' THEN
                            item := jsonb_set(item, '{tool_row_id}', to_jsonb(
                                regexp_replace(item->>'tool_row_id', ':documents_read$', ':read_file')
                            ));
                        END IF;
                        IF item->>'description' = 'Skill-bound tool documents_read' THEN
                            item := jsonb_set(item, '{description}', '"Skill-bound tool read_file"');
                        END IF;
                    END IF;
                END IF;
                result := result || jsonb_build_array(item);
            END LOOP;
            RETURN result;
        END $$;
    """)
    ctx.execute("""
        CREATE FUNCTION pg_temp.file_graph(graph jsonb) RETURNS jsonb LANGUAGE plpgsql AS $$
        DECLARE
            name text;
            node jsonb;
        BEGIN
            IF jsonb_typeof(graph) IS DISTINCT FROM 'object' THEN RETURN graph; END IF;
            FOR name, node IN SELECT key, value FROM jsonb_each(graph) LOOP
                IF jsonb_typeof(node->'tools') = 'array' THEN
                    graph := jsonb_set(graph, ARRAY[name, 'tools'], pg_temp.file_tools(node->'tools'));
                END IF;
            END LOOP;
            RETURN graph;
        END $$;
    """)
    ctx.execute("""
        UPDATE agent_skills SET tool_refs = pg_temp.file_tools(tool_refs)
        WHERE tool_refs::text LIKE '%"documents_read"%'
    """)
    ctx.execute("""
        UPDATE nodes SET tools = pg_temp.file_tools(tools)
        WHERE tools::text LIKE '%"documents_read"%'
    """)
    ctx.execute("""
        UPDATE flows SET nodes = pg_temp.file_graph(nodes::jsonb)
        WHERE nodes::text LIKE '%"documents_read"%'
    """)
    ctx.execute("""
        UPDATE flows SET branches = (
            SELECT jsonb_object_agg(name, CASE WHEN jsonb_typeof(branch->'nodes') = 'object'
                THEN jsonb_set(branch, '{nodes}', pg_temp.file_graph(branch->'nodes'))
                ELSE branch END)
            FROM jsonb_each(branches::jsonb) AS entries(name, branch)
        ) WHERE jsonb_typeof(branches::jsonb) = 'object' AND branches::text LIKE '%"documents_read"%'
    """)
    ctx.execute("DROP FUNCTION pg_temp.file_graph(jsonb)")
    ctx.execute("DROP FUNCTION pg_temp.file_tools(jsonb)")


def downgrade(ctx: MigrationContext) -> None:
    """Assigning a narrower reader to an existing read_file reference would lose data."""
    _ = ctx
