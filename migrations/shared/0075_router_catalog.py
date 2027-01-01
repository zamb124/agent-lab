"""Private, version-bound Router projections. No credentials, balances or provider configuration."""

from oxyde.migrations import MigrationContext

depends_on = "0074_router_identity"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        CREATE TABLE public.router_catalog_versions (
            dependency text PRIMARY KEY,
            generation bigint NOT NULL
        )
    """)
    ctx.execute("""
        CREATE TABLE public.router_catalogs (
            key_id text NOT NULL REFERENCES public.api_keys(key_id) ON DELETE CASCADE,
            release text NOT NULL CHECK (length(release) BETWEEN 1 AND 128),
            model_ids text[] NOT NULL,
            stamp jsonb NOT NULL,
            valid_until timestamptz NOT NULL,
            models jsonb NOT NULL CHECK (jsonb_typeof(models) = 'array'),
            PRIMARY KEY (key_id, release)
        )
    """)
    # Increment under the row lock. Sequence allocation order is not commit order.
    ctx.execute("""
        CREATE FUNCTION public.router_catalog_changed() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            before_id text;
            after_id text;
        BEGIN
            IF TG_OP = 'TRUNCATE' THEN
                after_id := 'catalog:reset';
            ELSIF TG_TABLE_NAME = 'companies' THEN
                IF TG_OP = 'UPDATE' AND OLD.company_id = NEW.company_id
                    AND OLD.owner_user_id IS NOT DISTINCT FROM NEW.owner_user_id
                    AND OLD.status IS NOT DISTINCT FROM NEW.status
                    AND OLD.metadata->'agreement_id' IS NOT DISTINCT FROM NEW.metadata->'agreement_id'
                    AND OLD.metadata->'ai_providers' IS NOT DISTINCT FROM NEW.metadata->'ai_providers'
                THEN RETURN NULL; END IF;
                before_id := 'company:' || OLD.company_id;
                after_id := 'company:' || NEW.company_id;
            ELSIF TG_TABLE_NAME = 'legal_records' THEN
                IF OLD.purpose IN ('offered', 'accepted', 'activated', 'joined', 'workspace_hold') THEN
                    before_id := 'legal:' || OLD.subject_id;
                END IF;
                IF NEW.purpose IN ('offered', 'accepted', 'activated', 'joined', 'workspace_hold') THEN
                    after_id := 'legal:' || NEW.subject_id;
                END IF;
            ELSIF TG_TABLE_NAME = 'ai_models' THEN
                IF TG_OP = 'UPDATE' AND ROW(
                    OLD.ai_model_id, OLD.provider, OLD.model_id, OLD.capabilities, OLD.input_modalities,
                    OLD.context_length, OLD.supports_tools, OLD.availability_status, OLD.payload
                ) IS NOT DISTINCT FROM ROW(
                    NEW.ai_model_id, NEW.provider, NEW.model_id, NEW.capabilities, NEW.input_modalities,
                    NEW.context_length, NEW.supports_tools, NEW.availability_status, NEW.payload
                ) THEN RETURN NULL; END IF;
                before_id := 'model:' || OLD.ai_model_id;
                after_id := 'model:' || NEW.ai_model_id;
            ELSE
                RAISE EXCEPTION 'Invalid catalog dependency';
            END IF;
            INSERT INTO public.router_catalog_versions AS v (dependency, generation)
              SELECT DISTINCT d, 1 FROM unnest(ARRAY[before_id, after_id]) d WHERE d IS NOT NULL ORDER BY d
              ON CONFLICT (dependency) DO UPDATE SET generation = v.generation + 1;
            RETURN NULL;
        END
        $$
    """)
    for table in ("companies", "legal_records", "ai_models"):
        ctx.execute(f"""
            CREATE TRIGGER router_catalog_changed AFTER INSERT OR UPDATE OR DELETE ON public.{table}
            FOR EACH ROW EXECUTE FUNCTION public.router_catalog_changed()
        """)
        ctx.execute(f"""
            CREATE TRIGGER router_catalog_reset AFTER TRUNCATE ON public.{table}
            FOR EACH STATEMENT EXECUTE FUNCTION public.router_catalog_changed()
        """)
    ctx.execute("""
        CREATE FUNCTION public.router_catalog_stamp(k public.api_keys, ids text[])
        RETURNS jsonb LANGUAGE sql STABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
            SELECT jsonb_build_array(
                -- Key generation is checked live. Rotation and renaming do not alter model grants.
                k.company_id, k.created_by,
                encode(sha256(convert_to(k.router_policy::text, 'UTF8')), 'hex'),
                (SELECT jsonb_object_agg(v.dependency, v.generation)
                   FROM public.router_catalog_versions v
                  WHERE v.dependency = ANY (
                    ARRAY['catalog:reset', 'company:system', 'company:' || k.company_id, 'legal:' || k.company_id,
                          'legal:' || (c.metadata->>'agreement_id')]
                    || ARRAY(SELECT 'model:' || id FROM unnest(ids) id)
                  ))
            )
            FROM public.companies c WHERE c.company_id = k.company_id
        $$
    """)
    ctx.execute("""
        CREATE FUNCTION public.router_catalog(p_digest text, p_release text, p_snapshot text,
                                              p_previous boolean, p_epoch bigint)
        RETURNS TABLE(outcome text, models text)
        LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            fresh record;
            k jsonb;
        BEGIN
            -- OpenFGA can take longer than rotation overlap. Read the actual generation again.
            SELECT * INTO fresh FROM public.router_identity(p_digest);
            k := fresh.snapshot::jsonb;
            IF k IS NULL OR fresh.previous IS DISTINCT FROM p_previous
               OR (k - 'last_used' - 'observed_at') <> (p_snapshot::jsonb - 'last_used' - 'observed_at')
            THEN outcome := 'expired';
            ELSIF fresh.changing IS DISTINCT FROM false THEN outcome := 'unavailable';
            ELSIF fresh.epoch IS DISTINCT FROM p_epoch THEN outcome := 'denied';
            ELSE
                SELECT p.models::text INTO models
                  FROM public.router_catalogs p JOIN public.api_keys a USING (key_id)
                 WHERE p.key_id = k->>'key_id' AND p.release = p_release
                   AND a.revision = (k->>'revision')::bigint
                   AND a.router_policy = k->'policy' AND a.company_id = k->>'company_id'
                   AND a.created_by = k->>'created_by' AND a.revoked IS FALSE AND a.paused IS FALSE
                   AND p.stamp = public.router_catalog_stamp(a, p.model_ids)
                   AND clock_timestamp() < least(p.valid_until, (k->>'valid_until')::timestamptz);
                outcome := CASE WHEN FOUND THEN 'ok' ELSE 'unavailable' END;
            END IF;
            RETURN NEXT;
        END
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_catalog(text,text,text,boolean,bigint) FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("DROP FUNCTION public.router_catalog(text,text,text,boolean,bigint)")
    ctx.execute("DROP FUNCTION public.router_catalog_stamp(public.api_keys,text[])")
    for table in ("companies", "legal_records", "ai_models"):
        ctx.execute(f"DROP TRIGGER router_catalog_changed ON public.{table}")
        ctx.execute(f"DROP TRIGGER router_catalog_reset ON public.{table}")
    ctx.execute("DROP FUNCTION public.router_catalog_changed()")
    ctx.execute("DROP TABLE public.router_catalogs")
    ctx.execute("DROP TABLE public.router_catalog_versions")
