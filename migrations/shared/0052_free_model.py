"""One Free selection for company capabilities, chat and Flow."""

from oxyde.migrations import MigrationContext

depends_on = "0051_router_key_status"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    # Only typed company routes used this spelling for the free pool.
    # Never interpret arbitrary JSON (or a Flow's inherited selection) as a route.
    ctx.execute("""
        DO $$
        DECLARE
            scope text;
            route text[];
        BEGIN
            FOREACH scope IN ARRAY ARRAY[
                'llm_chat', 'llm_summarize', 'llm_format_markdown', 'llm_codegen', 'llm_vision',
                'image_gen', 'image_edit'
            ] LOOP
                route := ARRAY['ai_providers', scope];
                UPDATE companies SET metadata = jsonb_set(metadata, route || ARRAY['model'], '"free"', false)
                WHERE metadata #> route @> '{"provider":"linnex_llm","model":"auto"}';

                route := route || ARRAY['fallback_models'];
                UPDATE companies SET metadata = jsonb_set(metadata, route, (
                    SELECT jsonb_agg(
                        CASE WHEN choice @> '{"provider":"linnex_llm","model":"auto"}'
                             THEN jsonb_set(choice, '{model}', '"free"', false)
                             ELSE choice END ORDER BY idx
                    )
                    FROM jsonb_array_elements(metadata #> route) WITH ORDINALITY AS items(choice, idx)
                ), false)
                WHERE metadata #> route @> '[{"provider":"linnex_llm","model":"auto"}]';
            END LOOP;
        END $$;
    """)


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Cannot distinguish a newly selected Free route from a normalized one")
