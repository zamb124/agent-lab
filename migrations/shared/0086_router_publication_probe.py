"""Let the restricted identity reader verify a release without disclosing a customer route."""

from oxyde.migrations import MigrationContext

depends_on = "0085_router_receipt_batch"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        ALTER TABLE public.router_catalogs
            ADD COLUMN readiness_proof text CHECK (length(readiness_proof) BETWEEN 1 AND 512)
    """)
    ctx.execute("""
        CREATE INDEX router_catalog_probe_idx ON public.router_catalogs (release, valid_until DESC)
        WHERE readiness_proof IS NOT NULL
    """)
    ctx.execute("""
        CREATE FUNCTION public.router_publication_probe(p_release text) RETURNS text
        LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT p.readiness_proof
              FROM public.router_catalogs p JOIN public.api_keys k USING (key_id)
             WHERE p.release = p_release AND p.readiness_proof IS NOT NULL
               AND p.valid_until > statement_timestamp() AND NOT k.revoked AND NOT k.paused
               AND p.stamp = public.router_catalog_stamp(k, p.model_ids)
             ORDER BY p.valid_until DESC, p.key_id
             LIMIT 1
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_publication_probe(text) FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("DROP FUNCTION public.router_publication_probe(text)")
    ctx.execute("ALTER TABLE public.router_catalogs DROP COLUMN readiness_proof")
