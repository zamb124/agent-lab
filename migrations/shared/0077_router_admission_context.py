"""One bounded read for an application invocation. Discovery stays independent of private bindings."""

from oxyde.migrations import MigrationContext

depends_on = "0076_router_catalog"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    # NULL denotes a discovery-only publication from before this migration.
    ctx.execute("""
        ALTER TABLE public.router_catalogs
            ADD COLUMN bindings jsonb CHECK (jsonb_typeof(bindings) = 'object'),
            ADD COLUMN publication_id uuid NOT NULL DEFAULT gen_random_uuid()
    """)
    ctx.execute("""
        CREATE FUNCTION public.router_publication_changed() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            NEW.publication_id := gen_random_uuid();
            RETURN NEW;
        END
        $$
    """)
    ctx.execute("""
        CREATE TRIGGER router_publication_changed BEFORE UPDATE ON public.router_catalogs
        FOR EACH ROW EXECUTE FUNCTION public.router_publication_changed()
    """)
    # Project the same policy for the optimistic read and the locked generation.
    # A key may have 256 long aliases. Never send unrelated grants to the admission API.
    ctx.execute("""
        CREATE FUNCTION public.router_invocation_scope(k jsonb, aliases text[]) RETURNS jsonb
        LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
            SELECT CASE WHEN k IS NULL OR aliases IS NULL THEN k ELSE
                jsonb_set(k, '{policy}',
                    ((k -> 'policy') - 'grants' - 'publications') ||
                    jsonb_build_object(
                        'grants', coalesce(jsonb_object_agg(name, methods) FILTER (WHERE methods IS NOT NULL), '{}'),
                        'publications', jsonb_object_agg(name, pin) FILTER (WHERE pin IS NOT NULL)
                    )
                ) END
              FROM (
                  SELECT name, k -> 'policy' -> 'grants' -> name AS methods,
                         k -> 'policy' -> 'publications' -> name AS pin
                    FROM unnest(aliases) AS requested(name)
              ) AS granted
        $$
    """)
    ctx.execute("""
        CREATE FUNCTION public.router_admission_context(
            p_digest text, p_release text, p_aliases text[], p_method text
        ) RETURNS TABLE(
            snapshot text, previous boolean, principal text, resource text, epoch bigint, changing boolean,
            publication_id text, choices text
        )
        LANGUAGE sql VOLATILE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT public.router_invocation_scope(i.snapshot::jsonb, p_aliases)::text,
                   i.previous, i.principal, i.resource, i.epoch, i.changing,
                   p.publication_id::text,
                   CASE WHEN p.publication_id IS NOT NULL THEN (
                       SELECT jsonb_object_agg(name, p.bindings -> name -> p_method)::text
                         FROM unnest(p_aliases) AS alias(name)
                   ) END
              FROM public.router_identity(p_digest) i
              JOIN public.api_keys a ON a.key_id = (i.snapshot::jsonb ->> 'key_id')
                                    AND a.revision = (i.snapshot::jsonb ->> 'revision')::bigint
              LEFT JOIN public.router_catalogs p
                ON p.key_id = a.key_id AND p.release = p_release
               AND p.bindings IS NOT NULL AND p.valid_until > clock_timestamp()
               AND p.stamp = public.router_catalog_stamp(a, p.model_ids)
             WHERE cardinality(p_aliases) BETWEEN 1 AND 4 AND array_ndims(p_aliases) = 1
               AND array_position(p_aliases, NULL) IS NULL
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_admission_context(text,text,text[],text) FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("DROP FUNCTION public.router_admission_context(text,text,text[],text)")
    ctx.execute("DROP FUNCTION public.router_invocation_scope(jsonb,text[])")
    ctx.execute("DROP TRIGGER router_publication_changed ON public.router_catalogs")
    ctx.execute("DROP FUNCTION public.router_publication_changed()")
    ctx.execute("ALTER TABLE public.router_catalogs DROP COLUMN publication_id, DROP COLUMN bindings")
