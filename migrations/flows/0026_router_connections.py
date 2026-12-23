"""Remove empty authoring transport fields. Refuse to reinterpret a credential as Managed."""

from oxyde.migrations import MigrationContext

depends_on = "0025_instants"


def upgrade(ctx: MigrationContext) -> None:
    # Only walk documented containers. Prompt examples, extra_request_body, tool arguments,
    # variables and non-LLM resource configs are arbitrary user JSON.
    ctx.execute("""
        CREATE OR REPLACE FUNCTION pg_temp.router_graph(
            doc jsonb, kind text, tenant text, location text
        ) RETURNS jsonb LANGUAGE plpgsql STABLE STRICT AS $$
        DECLARE
            k text;
            v jsonb;
            child text;
            pos integer;
            target_type text;
        BEGIN
            IF kind IN ('tools', 'fallback_models') AND jsonb_typeof(doc) = 'array' THEN
                child := CASE kind WHEN 'tools' THEN 'tool' ELSE 'attempt' END;
                FOR pos IN 0 .. jsonb_array_length(doc) - 1 LOOP
                    doc := jsonb_set(doc, ARRAY[pos::text], pg_temp.router_graph(
                        doc->pos, child, tenant, location || '[' || pos || ']'));
                END LOOP;
                RETURN doc;
            END IF;
            IF jsonb_typeof(doc) <> 'object' THEN RETURN doc; END IF;
            IF kind IN ('llm', 'attempt') THEN
                FOREACH k IN ARRAY ARRAY['api_key','base_url','folder_id','extra_request_headers','connection_id'] LOOP
                    IF doc ? k THEN
                        IF doc->k <> 'null'::jsonb THEN
                            RAISE EXCEPTION 'Router migration blocked at %.%: assign an approved connection first', location, k;
                        END IF;
                        doc := doc - k;
                    END IF;
                END LOOP;
                IF doc->>'provider' = 'linnex_llm' AND doc->>'model' = 'auto' THEN
                    RAISE EXCEPTION 'Router migration blocked at %: explicitly choose inheritance or Free', location;
                END IF;
                IF (doc->>'provider' IS NULL) <> (doc->>'model' IS NULL) THEN
                    RAISE EXCEPTION 'Router migration blocked at %: incomplete model selection', location;
                END IF;
            ELSIF kind = 'resource' THEN
                IF NOT doc ? 'config' OR doc->'config' = 'null'::jsonb THEN RETURN doc; END IF;
                target_type := doc->>'resource_type';
                IF target_type IS NULL AND doc->>'resource_id' IS NOT NULL THEN
                    SELECT resource_type::text INTO target_type FROM resources
                    WHERE company_id = tenant AND resource_id = doc->>'resource_id';
                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'Router migration blocked at %: unresolved shared resource', location;
                    END IF;
                END IF;
                IF target_type = 'llm' THEN
                    RETURN jsonb_set(doc, '{config}', pg_temp.router_graph(
                        doc->'config', 'llm', tenant, location || '.config'));
                END IF;
                RETURN doc;
            END IF;
            FOR k, v IN SELECT key, value FROM jsonb_each(doc) LOOP
                child := CASE
                    WHEN kind = 'nodes' THEN 'node'
                    WHEN kind = 'branches' THEN 'branch'
                    WHEN kind = 'resources' THEN 'resource'
                    WHEN kind = 'node' AND k = 'llm' THEN 'llm'
                    WHEN kind = 'branch' AND k = 'nodes' THEN 'nodes'
                    WHEN kind IN ('node','branch','tool') AND k = 'resources' THEN 'resources'
                    WHEN kind IN ('node','tool') AND k = 'tools' THEN 'tools'
                    WHEN kind = 'llm' AND k = 'fallback_models' THEN 'fallback_models'
                END;
                IF child IS NOT NULL THEN
                    doc := jsonb_set(doc, ARRAY[k], pg_temp.router_graph(v, child, tenant, location || '.' || k));
                END IF;
            END LOOP;
            RETURN doc;
        END $$;
    """)
    # A single statement keeps all updates atomic even on a runner without a surrounding transaction.
    ctx.execute("""
        DO $$
        DECLARE
            spec record;
        BEGIN
            LOCK TABLE resources, nodes, flows, tools, agent_skills IN SHARE ROW EXCLUSIVE MODE;
            FOR spec IN SELECT * FROM (VALUES
                ('resources', 'resource_row_id', 'config', 'llm'),
                ('nodes', 'node_row_id', 'llm', 'llm'),
                ('nodes', 'node_row_id', 'resources', 'resources'),
                ('nodes', 'node_row_id', 'tools', 'tools'),
                ('flows', 'flow_row_id', 'nodes', 'nodes'),
                ('flows', 'flow_row_id', 'resources', 'resources'),
                ('flows', 'flow_row_id', 'branches', 'branches'),
                ('tools', 'tool_row_id', 'resources', 'resources'),
                ('agent_skills', 'agent_skill_row_id', 'tool_refs', 'tools')
            ) AS fields(tbl, pk, col, kind) LOOP
                EXECUTE format(
                    'WITH scanned AS MATERIALIZED (
                        SELECT %1$I AS id, pg_temp.router_graph(%2$I, %3$L, company_id, %4$L || %1$I || %5$L) AS clean
                        FROM %6$I WHERE %2$I IS NOT NULL AND %1$I IS NOT NULL AND company_id IS NOT NULL %7$s
                    )
                    UPDATE %6$I AS dst SET %2$I = scanned.clean FROM scanned
                    WHERE dst.%1$I = scanned.id AND scanned.clean IS NOT NULL AND dst.%2$I IS DISTINCT FROM scanned.clean',
                    spec.pk, spec.col, spec.kind, spec.tbl || '.', '.' || spec.col, spec.tbl,
                    CASE WHEN spec.tbl = 'resources' THEN 'AND resource_type = ''llm''' ELSE '' END
                );
            END LOOP;
        END $$;
    """)
    ctx.execute("DROP FUNCTION pg_temp.router_graph(jsonb, text, text, text)")


def downgrade(ctx: MigrationContext) -> None:
    """Omitted optional fields are valid for the previous reader."""
    _ = ctx
