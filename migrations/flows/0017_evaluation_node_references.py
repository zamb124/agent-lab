"""Evaluation cases store node IDs. Never discard a configured node body."""

depends_on = "0016_create_flow_dispatches_table"


def upgrade(ctx):
    ctx.execute("""
        DO $$
        DECLARE invalid_case text;
        BEGIN
            SELECT c.case_id INTO invalid_case
            FROM evaluation_cases c, jsonb_array_elements(c.turns) t
            WHERE (t #>> '{input,type}' = 'node' AND (
                coalesce(t #>> '{input,node_id}', '') !~ '[^[:space:]]'
                OR t #>> '{input,node}' IS NOT NULL
            )) OR EXISTS (
                SELECT 1 FROM jsonb_array_elements(t->'checks') k
                WHERE k->>'judge_node' IS NOT NULL
                   OR (k->>'type' = 'llm_judge' AND coalesce(k->>'judge_node_id', '') !~ '[^[:space:]]')
                   OR (k->>'type' = 'builtin_metric' AND k->>'judge_node_id' !~ '[^[:space:]]')
            )
            LIMIT 1;
            IF invalid_case IS NOT NULL THEN
                RAISE EXCEPTION 'Bind evaluation nodes in FlowConfig before migrating case %', invalid_case;
            END IF;
        END $$;
    """)
    ctx.execute("""
        UPDATE evaluation_cases c SET turns = (
            SELECT jsonb_agg(
                CASE WHEN t ? 'checks' THEN jsonb_set(t #- '{input,node}', '{checks}', (
                    SELECT coalesce(jsonb_agg(k - 'judge_node' ORDER BY n), '[]'::jsonb)
                    FROM jsonb_array_elements(t->'checks') WITH ORDINALITY AS checks(k, n)
                )) ELSE t #- '{input,node}' END ORDER BY pos
            )
            FROM jsonb_array_elements(c.turns) WITH ORDINALITY AS items(t, pos)
        )
        WHERE jsonb_path_exists(turns, '$[*].input.node')
           OR jsonb_path_exists(turns, '$[*].checks[*].judge_node')
    """)


def downgrade(ctx):
    """The removed null fields carry no data."""
