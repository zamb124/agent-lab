"""Restricted first read for Router. Publication of a grant still belongs to the writer."""

from oxyde.migrations import MigrationContext

depends_on = "0074_router_review_delivery"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        CREATE FUNCTION public.company_grant_snapshot(p_scope text, p_user text)
        RETURNS TABLE(revision bigint, pending bigint, uncertain boolean)
        LANGUAGE plpgsql VOLATILE STRICT SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NOT EXISTS (SELECT FROM public.users u WHERE u.user_id = p_user AND u.status = 'active')
            THEN RETURN; END IF;
            RETURN QUERY
                SELECT e.revision, e.pending::bigint, e.uncertain FROM public.company_grant_epochs e
                 WHERE e.scope = p_scope;
            IF NOT FOUND THEN
                -- Initialize pre-migration grants once. A competing writer wins if it starts first.
                RETURN QUERY
                INSERT INTO public.company_grant_epochs AS e (scope, revision, pending, uncertain)
                     VALUES (p_scope, 0, 0, false)
                     ON CONFLICT (scope) DO UPDATE SET scope = EXCLUDED.scope
                  RETURNING e.revision, e.pending::bigint, e.uncertain;
            END IF;
        END
        $$
    """)
    ctx.execute("""
        CREATE FUNCTION public.router_identity(p_digest text)
        RETURNS TABLE(snapshot text, previous boolean, principal text, resource text,
                      epoch bigint, changing boolean)
        LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            k jsonb;
            company text;
            octets bytea;
        BEGIN
            k := public.router_key_access(p_digest, false);
            IF k IS NULL THEN RETURN; END IF;
            SELECT a.key_hash <> p_digest INTO previous FROM public.api_keys a
             WHERE a.key_id = k->>'key_id' AND a.revision = (k->>'revision')::bigint
               AND (a.key_hash = p_digest OR a.previous_hash = p_digest);
            IF NOT FOUND THEN RETURN; END IF;
            snapshot := k::text;
            company := k->>'company_id';
            -- The same opaque OpenFGA segment as core.authz.ids. Avoid expanding normal IDs.
            IF company ~ '[^a-zA-Z0-9._~@+*-]' THEN
                octets := convert_to(company, 'UTF8');
                SELECT string_agg(CASE WHEN chr(b) ~ '^[a-zA-Z0-9._~@+*-]$' THEN chr(b)
                                       ELSE '%' || upper(lpad(to_hex(b), 2, '0')) END, '' ORDER BY i)
                  INTO company FROM (SELECT i, get_byte(octets, i) b
                                    FROM generate_series(0, length(octets)-1) i) segments;
            END IF;
            resource := 'company:' || company;
            principal := 'user:' || (k->>'created_by');
            SELECT g.revision, g.pending <> 0 OR g.uncertain INTO epoch, changing
              FROM public.company_grant_snapshot(resource || '#' || principal, k->>'created_by') g;
            RETURN NEXT;
        END
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_identity(text) FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("DROP FUNCTION public.router_identity(text)")
        ctx.execute("DROP FUNCTION public.company_grant_snapshot(text, text)")
