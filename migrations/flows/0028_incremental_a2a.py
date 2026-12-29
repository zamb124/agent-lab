"""Keep task headers and ordered artifact bodies in their existing owner tables."""

depends_on = "0027_create_assistant_publications_table"


def upgrade(ctx):
    ctx.execute("LOCK TABLE a2a_task_projections IN SHARE ROW EXCLUSIVE MODE")
    ctx.execute("""
        CREATE FUNCTION chat_artifact_text(doc jsonb) RETURNS text
        LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT AS $$
            -- Part boundaries are transport details. Match the concatenation
            -- used by the UI and pass one text part to the visibility policy.
            WITH body AS (
                SELECT string_agg(part->>'text', '' ORDER BY ordinal) AS content
                FROM jsonb_array_elements(doc->'parts') WITH ORDINALITY AS p(part, ordinal)
            )
            SELECT public.chat_visible_text(jsonb_build_object('artifacts', jsonb_build_array(
                jsonb_build_object('name', doc->'name', 'parts', jsonb_build_array(
                    jsonb_build_object('text', body.content)
                ))
            ))) FROM body WHERE body.content IS NOT NULL
        $$
    """)
    ctx.execute("CREATE UNIQUE INDEX a2a_artifact_order ON a2a_artifact_projections(task_id, ordinal)")
    ctx.execute("CREATE UNIQUE INDEX a2a_artifact_identity ON a2a_artifact_projections(task_id, artifact_id)")
    ctx.execute("ALTER TABLE a2a_task_event_dedup ADD COLUMN publish_lease_until timestamptz")
    ctx.execute("CREATE UNIQUE INDEX a2a_event_order ON a2a_task_event_dedup(task_id, sequence)")
    ctx.execute("CREATE UNIQUE INDEX a2a_event_identity ON a2a_task_event_dedup(task_id, event_identity)")
    ctx.execute("""
        CREATE INDEX chat_artifact_trgm ON a2a_artifact_projections
        USING gin (lower(chat_artifact_text(artifact_json)) gin_trgm_ops)
    """)
    # The old writer repeatedly round-tripped Struct doubles through JSON.
    # Compare only differing paths. Never tolerate a missing key, changed integer,
    # different array order, or a difference beyond one binary64 rounding step.
    ctx.execute("""
        CREATE FUNCTION pg_temp.a2a_same(x jsonb, y jsonb) RETURNS boolean
        LANGUAGE plpgsql IMMUTABLE AS $$
        BEGIN
            IF x IS NULL OR y IS NULL THEN RETURN false; END IF;
            IF x = y THEN RETURN true; END IF;
            IF jsonb_typeof(x) <> jsonb_typeof(y) THEN RETURN false; END IF;
            CASE jsonb_typeof(x)
                WHEN 'number' THEN
                    RETURN trunc(x::numeric) <> x::numeric AND trunc(y::numeric) <> y::numeric
                        AND abs(x::numeric - y::numeric)
                            <= greatest(abs(x::numeric), abs(y::numeric)) * 2.220446049250313e-16;
                WHEN 'object' THEN
                    RETURN NOT EXISTS (
                        SELECT 1 FROM jsonb_each(x) a FULL JOIN jsonb_each(y) b USING (key)
                        WHERE NOT pg_temp.a2a_same(a.value, b.value)
                    );
                WHEN 'array' THEN
                    RETURN jsonb_array_length(x) = jsonb_array_length(y) AND NOT EXISTS (
                        SELECT 1 FROM jsonb_array_elements(x) WITH ORDINALITY a(value, i)
                        JOIN jsonb_array_elements(y) WITH ORDINALITY b(value, i) USING (i)
                        WHERE NOT pg_temp.a2a_same(a.value, b.value)
                    );
                ELSE RETURN false;
            END CASE;
        END $$;
    """)
    ctx.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM a2a_task_projections t
                WHERE NOT pg_temp.a2a_same(coalesce(t.task_json->'artifacts','[]'::jsonb), coalesce(
                    (SELECT jsonb_agg(a.artifact_json ORDER BY a.ordinal) FROM a2a_artifact_projections a
                     WHERE a.company_id=t.company_id AND a.task_id=t.task_id), '[]'::jsonb))
            ) THEN RAISE EXCEPTION 'A2A snapshot mismatch before normalization';
            END IF;
        END $$;
    """)
    ctx.execute("DROP FUNCTION pg_temp.a2a_same(jsonb, jsonb)")
    ctx.execute("UPDATE a2a_task_projections SET task_json=task_json - 'artifacts' WHERE task_json ? 'artifacts'")
    ctx.execute("ALTER TABLE a2a_task_projections ADD CONSTRAINT a2a_header CHECK (NOT (task_json ? 'artifacts'))")


def downgrade(ctx):
    ctx.execute("ALTER TABLE a2a_task_projections DROP CONSTRAINT a2a_header")
    ctx.execute("""
        UPDATE a2a_task_projections t SET task_json = t.task_json || jsonb_build_object('artifacts', f.items)
        FROM (SELECT task_id, company_id, jsonb_agg(artifact_json ORDER BY ordinal) AS items
              FROM a2a_artifact_projections GROUP BY task_id, company_id) f
        WHERE t.company_id=f.company_id AND t.task_id=f.task_id
    """)
    ctx.execute("DROP INDEX chat_artifact_trgm")
    ctx.execute("DROP INDEX a2a_event_identity")
    ctx.execute("DROP INDEX a2a_event_order")
    ctx.execute("ALTER TABLE a2a_task_event_dedup DROP COLUMN publish_lease_until")
    ctx.execute("DROP INDEX a2a_artifact_identity")
    ctx.execute("DROP INDEX a2a_artifact_order")
    ctx.execute("DROP FUNCTION chat_artifact_text(jsonb)")
