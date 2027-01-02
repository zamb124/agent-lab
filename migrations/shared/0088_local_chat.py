"""Authorize the deployed local chat model through the existing signed turn transaction."""

from oxyde.migrations import MigrationContext

depends_on = "0087_router_turns"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        CREATE TABLE public.router_local_policies (
            release text PRIMARY KEY, policy jsonb NOT NULL,
            publication_id uuid NOT NULL DEFAULT gen_random_uuid()
        )
    """)
    # Local inference has no provider credential. A release narrows the signed
    # caller's authority to a single pinned, ready model. All membership, epoch
    # and embed checks still run in router_turn_context below.
    ctx.execute("""
        CREATE FUNCTION public.router_local_turn(p_release text, intent jsonb)
        RETURNS public.router_turn_publications LANGUAGE plpgsql VOLATILE STRICT
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            pub public.router_turn_publications%ROWTYPE;
            policy jsonb;
            sel jsonb := intent->'selector';
            guest jsonb := intent->'publication';
            delegate jsonb;
            tenant text := intent->>'company';
            principal text := intent->>'executor';
        BEGIN
            SELECT p.policy, p.publication_id INTO policy, pub.publication_id
              FROM public.router_local_policies p WHERE p.release=p_release FOR SHARE;
            IF NOT FOUND OR intent->>'method' IS DISTINCT FROM 'chat/completions'
               OR tenant !~ '^[A-Za-z0-9._~+@*-]+$' OR tenant='*' OR coalesce(principal,'')=''
               OR sel-'scope' IS DISTINCT FROM policy->'selector'
               OR sel#>>'{scope,kind}'='provider_probe'
               OR (intent->>'max_tokens' IS NOT NULL AND
                   (intent->>'max_tokens')::bigint NOT BETWEEN 1 AND (policy->>'max_tokens')::bigint)
            THEN RETURN NULL; END IF;
            -- A stopped replica is not a quota failure. Check availability before
            -- touching the provider window, then lock the complete profile there.
            IF NOT EXISTS (SELECT FROM public.inference_models m WHERE m.api_model_id=sel->>'model'
                           AND m.kind='chat' AND m.status='ready' AND m.ready_until>clock_timestamp()
                           AND m.generation=policy#>>'{binding,free,generation}')
            THEN RETURN NULL; END IF;
            IF guest IS NOT NULL THEN
                SELECT d INTO delegate FROM jsonb_array_elements(policy->'delegates') d
                 WHERE d->>'company_id'=tenant AND d->'flow_id'=sel->'scope'
                   AND d->'branch_id'=guest->'branch_id' AND d->'embed_id'=guest->'embed_id'
                   AND d->'issuer'=guest->'issuer' AND d->>'payment'='free';
                IF NOT FOUND OR principal NOT IN (intent->>'actor',delegate->>'user_id')
                THEN RETURN NULL; END IF;
                principal := delegate->>'user_id';
            END IF;
            SELECT p->>'project_id' INTO pub.project_id FROM jsonb_array_elements(policy->'pools') p
             WHERE p->>'company_id'=tenant AND p->>'user_id'=principal AND p->'scope'=sel->'scope';
            IF guest IS NOT NULL AND pub.project_id IS DISTINCT FROM delegate->>'project_id'
            THEN RETURN NULL; END IF;
            pub.project_id := coalesce(pub.project_id,policy->>'project');
            IF coalesce(pub.project_id,'')='' THEN RETURN NULL; END IF;
            pub.resource := 'company:' || tenant;
            pub.executor := principal;
            pub.selector := sel;
            pub.bindings := jsonb_build_object('chat/completions',policy->'binding');
            RETURN pub;
        END
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_local_turn(text,jsonb) FROM PUBLIC")
    ctx.execute("ALTER FUNCTION public.router_validate_free(jsonb,text,text) RENAME TO router_validate_remote_free")
    ctx.execute("""
        CREATE FUNCTION public.router_validate_free(permit jsonb, model text, excluded text)
        RETURNS integer LANGUAGE plpgsql VOLATILE SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            row_model public.inference_models%ROWTYPE;
            delay integer;
        BEGIN
            IF permit->>'provider' IS DISTINCT FROM 'inference' THEN
                RETURN public.router_validate_remote_free(permit,model,excluded);
            END IF;
            -- Run after acquiring the Free window. A heartbeat may renew the same
            -- generation, but neither a new artifact nor a stale lease may pass.
            SELECT * INTO row_model FROM public.inference_models WHERE api_model_id=model FOR SHARE;
            IF NOT FOUND OR row_model.kind <> 'chat' OR row_model.status <> 'ready'
               OR row_model.ready_until IS NULL OR row_model.ready_until <= clock_timestamp()
               OR row_model.generation IS DISTINCT FROM permit->>'generation'
               OR row_model.hf_model_id IS DISTINCT FROM permit->>'hf_model_id'
               OR row_model.artifact_revision IS DISTINCT FROM permit->>'revision'
               OR row_model.artifact_digest IS DISTINCT FROM permit->>'sha256'
               OR row_model.params IS DISTINCT FROM permit->'params'
            THEN RETURN -1; END IF;
            SELECT retry_after INTO delay FROM public.router_free_pauses(jsonb_build_array('inference'));
            RETURN greatest(0,delay);
        END
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_validate_free(jsonb,text,text) FROM PUBLIC")
    ctx.execute(_context(local=True))


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute(_context(local=False))
    ctx.execute("DROP FUNCTION public.router_local_turn(text,jsonb)")
    ctx.execute("DROP FUNCTION public.router_validate_free(jsonb,text,text)")
    ctx.execute("ALTER FUNCTION public.router_validate_remote_free(jsonb,text,text) RENAME TO router_validate_free")
    ctx.execute("DROP TABLE public.router_local_policies")


def _context(*, local: bool) -> str:
    # Preserve 0087 on rollback without a second copy of the principal checks.
    resolver = """
            IF intent#>>'{selector,provider}'='inference' OR intent#>>'{selector,connection}'=':units' THEN
                pub := public.router_local_turn(p_release,intent);
                IF pub.publication_id IS NULL THEN RETURN NULL; END IF;
            ELSE""" if local else ""
    end = "END IF;" if local else ""
    external = "intent#>>'{selector,provider}' IS DISTINCT FROM 'inference' AND " if local else ""
    return f"""
        CREATE OR REPLACE FUNCTION public.router_turn_context(p_release text, intent jsonb, locked boolean)
        RETURNS jsonb LANGUAGE plpgsql VOLATILE STRICT SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            pub public.router_turn_publications%ROWTYPE;
            tenant text := intent->>'company';
            actor text := intent->>'actor';
            guest jsonb := intent->'publication';
            method text := intent->>'method';
            who text;
            epoch bigint;
            actors text[];
            epochs jsonb := '{{}}';
            edge text;
            account public.companies%ROWTYPE;
        BEGIN
            IF NOT (intent ?& ARRAY['company','actor','executor','selector','method','exp'])
               OR actor IS NULL OR actor = '' OR tenant IS NULL OR (intent->>'exp') IS NULL
               OR octet_length(intent::text) > 16384 THEN RETURN NULL; END IF;
            {resolver}
            BEGIN
                SELECT p.* INTO STRICT pub FROM public.router_turn_publications p
                 WHERE p.release = p_release AND p.company_id = tenant
                   AND p.selector->>'model' = intent#>>'{{selector,model}}'
                   AND p.selector->>'connection' = intent#>>'{{selector,connection}}'
                   AND p.selector = intent->'selector' AND p.bindings ? method
                   AND CASE WHEN guest IS NULL THEN p.executor = intent->>'executor'
                       ELSE method = 'chat/completions' AND intent->>'executor' IN (actor,p.executor)
                        AND p.delegates @> jsonb_build_array(jsonb_build_object(
                            'embed_id',guest->'embed_id','issuer',guest->'issuer','branch_id',guest->'branch_id'))
                       END;
            EXCEPTION WHEN no_data_found OR too_many_rows THEN RETURN NULL;
            END;
            {end}
            actors := ARRAY[pub.executor];
            IF guest IS NULL AND actor <> pub.executor THEN actors := array_append(actors,actor); END IF;
            FOR who IN SELECT id FROM unnest(actors) id ORDER BY id LOOP
                IF who = '' OR who = '*' OR who ~ '[:#[:space:]]' THEN RETURN NULL; END IF;
                edge := pub.resource || '#user:' || who;
                IF locked THEN
                    SELECT e.revision INTO epoch FROM public.users u, public.company_grant_epochs e
                     WHERE u.user_id = who AND u.status = 'active' AND e.scope = edge
                       AND e.pending = 0 AND NOT e.uncertain FOR SHARE OF u, e;
                ELSE
                    SELECT g.revision INTO epoch FROM public.company_grant_snapshot(edge, who) g
                     WHERE g.pending = 0 AND NOT g.uncertain;
                END IF;
                IF epoch IS NULL THEN RETURN NULL; END IF;
                epochs := epochs || jsonb_build_object(who,epoch);
            END LOOP;
            IF guest IS NOT NULL THEN
                IF guest->>'company_id' IS DISTINCT FROM tenant OR guest->>'visitor_id' IS DISTINCT FROM actor
                   OR guest->'flow_id' IS DISTINCT FROM pub.selector->'scope'
                   OR guest->>'branch_id' IS DISTINCT FROM intent->>'branch'
                   OR guest->>'expires_at' IS NULL OR coalesce(guest->>'session_id','') = ''
                THEN RETURN NULL; END IF;
                IF locked THEN
                    PERFORM FROM public.embed_configs e WHERE e.embed_id = guest->>'embed_id'
                       AND e.company_id = tenant AND e.flow_id = guest->>'flow_id' AND e.status = 'active'
                       AND e.branch_id = guest->>'branch_id' AND e.updated_at = (guest->>'revision')::timestamptz FOR SHARE;
                    IF NOT FOUND THEN RETURN NULL; END IF;
                    PERFORM FROM public.users u WHERE u.user_id = actor AND u.status = 'active'
                       AND CASE WHEN u.attributes->>'kind' = 'embed_session_guest'
                                THEN u.attributes->>'embed_session_id' = guest->>'session_id'
                                ELSE u.attributes->'runtime_identity' IS DISTINCT FROM 'true'::jsonb END FOR SHARE;
                    IF NOT FOUND THEN RETURN NULL; END IF;
                END IF;
            END IF;
            IF locked THEN
                SELECT * INTO account FROM public.companies WHERE company_id = tenant AND status = 'active' FOR UPDATE;
                IF NOT FOUND OR EXISTS (SELECT FROM unnest(actors) member_id
                    WHERE member_id IS DISTINCT FROM account.owner_user_id AND
                          coalesce(jsonb_array_length(account.members->member_id),0) = 0)
                THEN RETURN NULL; END IF;
                IF {external}NOT EXISTS (SELECT FROM public.router_turn_publications p WHERE p.release = p_release AND p.company_id = tenant
                  AND p.target_id = pub.target_id AND p.publication_id = pub.publication_id FOR SHARE)
                THEN RETURN NULL; END IF;
            END IF;
            IF (intent->>'exp')::bigint <= extract(epoch FROM clock_timestamp())
               OR (guest->>'expires_at')::timestamptz <= clock_timestamp()
               OR ({external}pub.stamp IS DISTINCT FROM public.router_catalog_dependencies(tenant, array_remove(ARRAY[pub.model_id], NULL)))
            THEN RETURN NULL; END IF;
            RETURN jsonb_build_object(
                'epochs',epochs,'resource',pub.resource,'project',pub.project_id,
                'publication_id',pub.publication_id,'binding',pub.bindings->method
            );
        END
        $$
    """
