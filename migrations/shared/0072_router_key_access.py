"""One identity operation for a Router key. Never return hashes or the other generation."""

from oxyde.migrations import MigrationContext

depends_on = "0071_router_review"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        CREATE FUNCTION router_key_access(p_digest text, p_mark boolean)
        RETURNS jsonb
        LANGUAGE plpgsql VOLATILE STRICT SECURITY INVOKER SET search_path = pg_catalog, public AS $$
        DECLARE
            k public.api_keys%ROWTYPE;
            observed_at timestamptz;
            valid_until timestamptz;
            current_generation boolean;
        BEGIN
            -- Only a real admission takes the row lock. Both paths use the
            -- same eligibility checks, including after a concurrent rotation.
            BEGIN
                IF p_mark THEN
                    SELECT a.* INTO STRICT k FROM public.api_keys a
                    WHERE a.key_hash = p_digest OR a.previous_hash = p_digest FOR UPDATE;
                ELSE
                    SELECT a.* INTO STRICT k FROM public.api_keys a
                    WHERE a.key_hash = p_digest OR a.previous_hash = p_digest;
                END IF;
            EXCEPTION WHEN NO_DATA_FOUND OR TOO_MANY_ROWS THEN
                RETURN NULL;
            END;
            IF k.revoked IS NOT FALSE OR k.paused IS NOT FALSE
               OR k.scopes IS DISTINCT FROM '["router:invoke"]'::jsonb
               OR k.router_policy->>'expires_at' IS NULL THEN
                RETURN NULL;
            END IF;
            observed_at := clock_timestamp();
            current_generation := k.key_hash = p_digest;
            valid_until := (k.router_policy->>'expires_at')::timestamptz;
            IF NOT current_generation THEN
                IF k.previous_valid_until IS NULL THEN RETURN NULL; END IF;
                valid_until := least(k.previous_valid_until, valid_until);
            END IF;
            IF observed_at >= valid_until THEN RETURN NULL; END IF;
            IF p_mark THEN
                IF current_generation THEN
                    UPDATE public.api_keys SET last_used = observed_at WHERE key_id = k.key_id;
                    k.last_used := observed_at;
                ELSE
                    UPDATE public.api_keys SET previous_last_used = observed_at WHERE key_id = k.key_id;
                    k.previous_last_used := observed_at;
                END IF;
            END IF;
            RETURN jsonb_build_object(
                'key_id', k.key_id, 'company_id', k.company_id, 'created_by', k.created_by,
                'revision', k.revision, 'policy', k.router_policy, 'observed_at', observed_at,
                'valid_until', valid_until,
                'last_used', CASE WHEN current_generation THEN k.last_used ELSE k.previous_last_used END
            );
        END
        $$
    """)


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("DROP FUNCTION router_key_access(text,boolean)")
