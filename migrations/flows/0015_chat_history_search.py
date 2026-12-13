"""Index only visible conversation text, including tasks predating projects."""

depends_on = "0014_create_chat_projects_table"


def upgrade(ctx):
    ctx.execute(
        "CREATE UNIQUE INDEX chat_project_session_owner ON chat_project_sessions (company_id, session_id)"
    )
    ctx.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    ctx.execute("""
        CREATE FUNCTION chat_visible_text(doc jsonb) RETURNS text
        LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT AS $$
        WITH history AS (
            SELECT message FROM jsonb_array_elements(doc->'history') message
            WHERE coalesce(nullif(message->>'taskId', ''), doc->>'id') = doc->>'id'
        ), questions AS (
            SELECT call FROM history, jsonb_array_elements(message #> '{metadata,tool_calls}') call
            WHERE message->>'role' = 'ROLE_AGENT' AND call->>'name' = 'ask_user'
        ), visible AS (
            SELECT message FROM history
            WHERE message->>'role' = 'ROLE_USER'
               OR (message->>'role' = 'ROLE_AGENT' AND (
                   (coalesce(message #>> '{metadata,tool_call_id}', '') = ''
                    AND coalesce(message #> '{metadata,tool_calls}', '[]') = '[]')
                   OR message #>> '{metadata,tool_call_id}' IN (SELECT call->>'id' FROM questions)
               ))
            UNION ALL
            SELECT artifact FROM jsonb_array_elements(doc->'artifacts') artifact
            WHERE artifact->>'name' IN ('response', 'operator_reply', 'user_message')
            UNION ALL
            SELECT doc #> '{status,message}' WHERE doc #>> '{status,state}' = 'TASK_STATE_COMPLETED'
        ), lines AS (
            SELECT part->>'text' AS line FROM visible, jsonb_array_elements(message->'parts') part
            UNION ALL
            SELECT call #>> '{arguments,question}' FROM questions
        )
        SELECT string_agg(line, chr(10)) FROM lines WHERE line <> ''
        $$
    """)
    ctx.execute(
        "CREATE INDEX chat_history_trgm ON a2a_task_projections "
        "USING gin (lower(chat_visible_text(task_json)) gin_trgm_ops)"
    )


def downgrade(ctx):
    ctx.execute("DROP INDEX chat_history_trgm")
    ctx.execute("DROP FUNCTION chat_visible_text(jsonb)")
    ctx.execute("DROP INDEX chat_project_session_owner")
