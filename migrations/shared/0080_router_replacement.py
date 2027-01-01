"""Consume one published connection change. Neither transport addresses nor credentials enter storage."""

from oxyde.migrations import MigrationContext

depends_on = "0079_router_free_receipts"

_SIGNATURE = "public.router_claim_replacement(text,text,text,text,text,bigint,text,text)"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        CREATE FUNCTION public.router_claim_replacement(
            p_digest text, p_operation text, p_request text, p_release text,
            p_scope text, p_epoch bigint, p_proof text, p_alternate text
        ) RETURNS boolean LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp SET lock_timeout = '350ms' AS $$
        DECLARE
            op public.router_operations%ROWTYPE;
            path jsonb;
            witness jsonb;
            fresh record;
            principal jsonb;
        BEGIN
            -- Do not let an unauthenticated operation id queue behind a tenant lock.
            SELECT * INTO op FROM public.router_operations WHERE operation_id = p_operation;
            path := op.network_path;
            witness := path -> 'replacement_grant';
            IF witness->>'proof_digest' IS DISTINCT FROM encode(sha256(convert_to(p_proof, 'UTF8')), 'hex')
               OR witness->>'release' IS DISTINCT FROM p_release
               OR witness->>'epoch' IS DISTINCT FROM p_epoch::text
               OR path->'can_replace' IS DISTINCT FROM 'true'::jsonb
               OR p_alternate IS DISTINCT FROM (CASE WHEN path->>'alternate_direct' = 'true'
                                                    THEN 'direct' ELSE path->>'alternate_proxy' END)
               OR op.request_digest IS DISTINCT FROM p_request
            THEN RETURN false; END IF;

            -- Match the writer's lock order. Re-read all time-sensitive facts after waiting.
            PERFORM FROM public.api_keys a WHERE a.key_id = op.principal_id FOR SHARE;
            IF NOT FOUND THEN RETURN false; END IF;
            PERFORM FROM public.users u, public.company_grant_epochs e
             WHERE u.user_id = op.user_id AND u.status = 'active'
               AND e.scope = p_scope AND e.revision = p_epoch AND e.pending = 0 AND NOT e.uncertain
               FOR SHARE OF u, e;
            IF NOT FOUND THEN RETURN false; END IF;
            PERFORM FROM public.companies c
             WHERE c.company_id = op.company_id AND c.status = 'active' FOR SHARE;
            IF NOT FOUND THEN RETURN false; END IF;
            PERFORM FROM public.router_operations r
             WHERE r.operation_id = p_operation AND r.network_path = path AND r.state = 'admitted'
               AND r.receipt IS NULL AND r.pending_receipt IS NULL FOR UPDATE;
            IF NOT FOUND THEN RETURN false; END IF;
            PERFORM FROM public.router_catalogs c
             WHERE c.key_id = op.principal_id AND c.release = p_release
               AND c.publication_id::text = witness->>'publication_id' FOR SHARE;
            IF NOT FOUND THEN RETURN false; END IF;

            SELECT * INTO fresh FROM public.router_admission_context(
                p_digest, p_release, ARRAY[op.model_id], op.endpoint
            );
            IF NOT FOUND THEN RETURN false; END IF;
            principal := fresh.snapshot::jsonb;
            IF fresh.changing IS DISTINCT FROM false OR fresh.epoch IS DISTINCT FROM p_epoch
               OR fresh.resource || '#' || fresh.principal IS DISTINCT FROM p_scope
               OR fresh.publication_id IS DISTINCT FROM witness->>'publication_id'
               OR fresh.previous::text IS DISTINCT FROM witness->>'previous'
               OR principal->>'revision' IS DISTINCT FROM witness->>'revision'
               OR principal->>'key_id' IS DISTINCT FROM op.principal_id
               OR principal->>'company_id' IS DISTINCT FROM op.company_id
               OR principal->>'created_by' IS DISTINCT FROM op.user_id
               OR fresh.choices::jsonb -> op.model_id ->> 'connection_revision' IS DISTINCT FROM op.connection_revision
            THEN RETURN false; END IF;

            -- Only consume the pre-bound alternate. Never accept a caller-supplied route or extend the hold.
            UPDATE public.router_operations SET network_path = path || jsonb_build_object(
                'can_replace', false, 'failed_proxy', path->'proxy', 'failed_direct', path->>'proxy' IS NULL,
                'proxy', path->'alternate_proxy', 'alternate_proxy', NULL, 'alternate_direct', false
            ), updated_at = clock_timestamp()
             WHERE operation_id = p_operation AND created_at + interval '180 seconds' > clock_timestamp();
            RETURN FOUND;
        END
        $$
    """)
    ctx.execute(f"REVOKE ALL ON FUNCTION {_SIGNATURE} FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute(f"DROP FUNCTION {_SIGNATURE}")
