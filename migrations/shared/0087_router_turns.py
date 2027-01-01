"""Signed turns use the same reserve, limits and journal as published application keys."""

from oxyde.migrations import MigrationContext

depends_on = "0086_router_publication_probe"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        CREATE TABLE public.router_free_observations (
            revision text PRIMARY KEY, observed_at timestamptz NOT NULL, proof jsonb,
            CHECK (proof IS NULL OR (proof->>'observed_at')::timestamptz = observed_at)
        )
    """)
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_free_since(p text, since_at timestamptz, excluded text)
        RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
            SELECT count(*) FROM public.router_operations
             WHERE tariff->>'source' = 'platform_free' AND tariff->>'provider' = p
               AND created_at > since_at - interval '24 hours'
               AND (state = 'admitted' OR created_at >= since_at OR updated_at >= since_at)
               AND operation_id IS DISTINCT FROM excluded
        $$
    """)
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_free_pauses(providers jsonb)
        RETURNS TABLE(provider text, retry_after integer)
        LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
            SELECT tariff->>'provider',
                   ceil(extract(epoch FROM max(updated_at + (receipt->>'provider_retry_after')::int
                       * interval '1 second') - statement_timestamp()))::integer
              FROM public.router_operations
             WHERE tariff->>'source' = 'platform_free'
               AND tariff->>'provider' IN (SELECT jsonb_array_elements_text(providers))
               AND state = 'rejected' AND receipt ? 'provider_retry_after'
               AND updated_at > statement_timestamp() - interval '24 hours'
             GROUP BY tariff->>'provider'
        $$
    """)
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_free_model_version(m public.ai_models)
        RETURNS text LANGUAGE sql STABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
            SELECT encode(sha256(convert_to(jsonb_build_array(
                m.ai_model_id, m.provider, m.model_id, m.is_free, m.free_reason, m.free_policy,
                extract(epoch FROM m.last_seen_at), m.capabilities, m.input_modalities, m.output_modalities,
                m.availability_status, m.context_length, m.payload
            )::text,'UTF8')), 'hex')
        $$
    """)
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_validate_free(
            permit jsonb, model text, excluded text
        ) RETURNS integer LANGUAGE plpgsql VOLATILE SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            p text := permit->>'provider';
            approval text;
            snapshot public.router_free_observations%ROWTYPE;
            entry public.ai_models%ROWTYPE;
            moment timestamptz;
            delay integer;
        BEGIN
            -- The caller owns the provider window. Follow the same lock order as Billing.
            IF permit->'managed' IS DISTINCT FROM 'true'::jsonb THEN
                IF p = 'openrouter' THEN
                    PERFORM FROM public.companies WHERE company_id = 'system' FOR SHARE;
                END IF;
                SELECT change_id INTO approval FROM public.free_provider_approvals WHERE provider = p FOR SHARE;
                IF approval IS DISTINCT FROM permit->>'approval' THEN RETURN -1; END IF;
            END IF;
            IF permit->>'revision' IS NOT NULL THEN
                SELECT * INTO snapshot FROM public.router_free_observations WHERE revision=permit->>'revision' FOR SHARE;
            END IF;
            SELECT * INTO entry FROM public.ai_models WHERE provider=p AND model_id=model FOR SHARE;
            IF NOT FOUND OR public.router_free_model_version(entry) IS DISTINCT FROM permit->>'model_version'
                THEN RETURN -1; END IF;
            moment := clock_timestamp();
            IF permit->>'until' IS NULL OR (permit->>'until')::timestamptz <= moment
               OR entry.last_seen_at IS NULL OR entry.last_seen_at > moment
               OR entry.last_seen_at + make_interval(secs => (permit->>'ttl')::integer) <= moment
            THEN RETURN -1; END IF;
            IF snapshot.proof IS NOT NULL AND snapshot.observed_at <= moment AND
                snapshot.observed_at + make_interval(secs => least(300,(permit->>'ttl')::integer)) > moment THEN
                IF snapshot.observed_at IS DISTINCT FROM (permit->>'observation')::timestamptz OR
                    (permit->'automatic' = 'true'::jsonb AND snapshot.proof->'blocked' IS DISTINCT FROM 'true'::jsonb)
                THEN RETURN -1; END IF;
                IF (snapshot.proof->>'remaining')::bigint <= public.router_free_since(p,snapshot.observed_at,excluded)
                THEN RETURN greatest(1,ceil(extract(epoch FROM (
                    date_trunc('day',moment,'UTC') + interval '24 hours' - moment)))::integer); END IF;
            ELSIF permit->'automatic' = 'true'::jsonb OR permit->>'observation' IS NOT NULL THEN
                RETURN -1;
            END IF;
            SELECT retry_after INTO delay FROM public.router_free_pauses(jsonb_build_array(p));
            RETURN greatest(0,delay);
        END
        $$
    """)
    ctx.execute("""
        CREATE TABLE public.router_turn_publications (
            release text NOT NULL, company_id text NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
            target_id text NOT NULL, model_id text, stamp jsonb NOT NULL,
            selector jsonb NOT NULL, bindings jsonb NOT NULL, executor text NOT NULL, project_id text NOT NULL,
            delegates jsonb NOT NULL, resource text NOT NULL,
            readiness_proof text NOT NULL CHECK (length(readiness_proof) BETWEEN 1 AND 512),
            publication_id uuid NOT NULL DEFAULT gen_random_uuid(),
            PRIMARY KEY (release,company_id,target_id)
        )
    """)
    ctx.execute("""
        CREATE INDEX router_turn_lookup ON public.router_turn_publications
            (release,company_id,(selector->>'model'),(selector->>'connection'))
    """)
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_catalog_dependencies(tenant text, ids text[])
        RETURNS jsonb LANGUAGE sql STABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
            SELECT coalesce((SELECT jsonb_object_agg(v.dependency, v.generation)
                   FROM public.router_catalog_versions v
                  WHERE v.dependency = ANY (
                    ARRAY['catalog:reset', 'company:system', 'company:' || tenant, 'legal:' || tenant,
                          'legal:' || (c.metadata->>'agreement_id')]
                    || ARRAY(SELECT 'model:' || id FROM unnest(ids) id)
                  )), 'null'::jsonb)
            FROM public.companies c WHERE c.company_id = tenant
        $$
    """)
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_catalog_stamp(k public.api_keys, ids text[])
        RETURNS jsonb LANGUAGE sql STABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
            SELECT jsonb_build_array(k.company_id, k.created_by,
                encode(sha256(convert_to(k.router_policy::text, 'UTF8')), 'hex'),
                public.router_catalog_dependencies(k.company_id,ids))
        $$
    """)
    ctx.execute("""
        CREATE FUNCTION public.router_turn_probe(p_release text) RETURNS text
        LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT p.readiness_proof FROM public.router_turn_publications p
             WHERE p.release = p_release
               AND p.stamp = public.router_catalog_dependencies(p.company_id, array_remove(ARRAY[p.model_id], NULL))
             LIMIT 1
        $$
    """)
    ctx.execute("""
        CREATE FUNCTION public.router_turn_context(p_release text, intent jsonb, locked boolean)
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
            epochs jsonb := '{}';
            edge text;
            account public.companies%ROWTYPE;
        BEGIN
            IF NOT (intent ?& ARRAY['company','actor','executor','selector','method','exp'])
               OR actor IS NULL OR actor = '' OR tenant IS NULL OR (intent->>'exp') IS NULL
               OR octet_length(intent::text) > 16384 THEN RETURN NULL; END IF;
            BEGIN
                SELECT p.* INTO STRICT pub FROM public.router_turn_publications p
                 WHERE p.release = p_release AND p.company_id = tenant
                   AND p.selector->>'model' = intent#>>'{selector,model}'
                   AND p.selector->>'connection' = intent#>>'{selector,connection}'
                   AND p.selector = intent->'selector' AND p.bindings ? method
                   AND CASE WHEN guest IS NULL THEN p.executor = intent->>'executor'
                       ELSE method = 'chat/completions' AND intent->>'executor' IN (actor,p.executor)
                        AND p.delegates @> jsonb_build_array(jsonb_build_object(
                            'embed_id',guest->'embed_id','issuer',guest->'issuer','branch_id',guest->'branch_id'))
                       END;
            EXCEPTION WHEN no_data_found OR too_many_rows THEN RETURN NULL;
            END;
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
                PERFORM FROM public.router_turn_publications p WHERE p.release = p_release AND p.company_id = tenant
                  AND p.target_id = pub.target_id AND p.publication_id = pub.publication_id FOR SHARE;
                IF NOT FOUND THEN RETURN NULL; END IF;
            END IF;
            IF (intent->>'exp')::bigint <= extract(epoch FROM clock_timestamp())
               OR (guest->>'expires_at')::timestamptz <= clock_timestamp()
               OR pub.stamp IS DISTINCT FROM public.router_catalog_dependencies(tenant, array_remove(ARRAY[pub.model_id], NULL))
            THEN RETURN NULL; END IF;
            RETURN jsonb_build_object(
                'epochs',epochs,'resource',pub.resource,'project',pub.project_id,
                'publication_id',pub.publication_id,'binding',pub.bindings->method
            );
        END
        $$
    """)
    ctx.execute("""
        CREATE FUNCTION public.router_turn_lookup(p_release text, request text)
        RETURNS text LANGUAGE sql VOLATILE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT public.router_turn_context(p_release,request::jsonb,false)::text
        $$
    """)
    # Only the two authenticated wrappers may call the writer. Both already own the company lock.
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_reserve_published(
            p_release text, p_epoch bigint, cmd jsonb, account public.companies,
            key_ref text, owner_id text, project text, managed boolean, binding jsonb, key_limit numeric, p_digest text
        ) RETURNS text LANGUAGE plpgsql VOLATILE SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            tenant text := account.company_id;
            aliases text[] := ARRAY(SELECT jsonb_array_elements_text(cmd->'aliases'));
            attempt integer := (cmd->>'attempt')::integer;
            chosen text := aliases[attempt+1];
            method text := cmd->>'method';
            payer text;
            path jsonb;
            prior public.router_operations%ROWTYPE;
            quota bigint;
            terms jsonb;
            tariff_snapshot jsonb;
            maximum numeric := 0;
            already_held numeric;
            project_limit numeric;
            fx public.exchange_rates%ROWTYPE;
            observed timestamptz;
            midnight timestamptz;
            free jsonb := binding->'free';
            delay integer;
        BEGIN
            IF coalesce(cmd->>'scope_digest','') !~ '^[a-f0-9]{64}$'
               OR coalesce(cmd->>'request_digest','') !~ '^[a-f0-9]{64}$'
               OR coalesce(cmd->>'origin','') !~ '^[a-f0-9]{64}$'
               OR coalesce(cmd->>'settlement_digest','') !~ '^[a-f0-9]{64}$'
            THEN RETURN 'denied'; END IF;
            payer := CASE WHEN managed THEN 'platform' ELSE 'company' END;
            path := jsonb_strip_nulls(binding->'path');
            IF binding->>'connection_revision' IS DISTINCT FROM cmd->>'connection_revision'
               OR path->>'origin' IS DISTINCT FROM cmd->>'origin'
               OR coalesce(path->>'network','') !~ '^[a-f0-9]{64}$'
               OR (path->>'can_replace')::boolean IS DISTINCT FROM (cmd->>'replacement_digest' IS NOT NULL)
            THEN RETURN 'stale'; END IF;
            IF path->>'can_replace' = 'true' THEN
                IF cmd->>'replacement_digest' !~ '^[a-f0-9]{64}$' THEN RETURN 'denied'; END IF;
                path := path || jsonb_build_object('replacement_grant', jsonb_build_object(
                    'release',p_release,'publication_id',cmd->>'publication_id','epoch',p_epoch,
                    'previous',(cmd->>'previous')::boolean,'revision',cmd->'revision','proof_digest',cmd->>'replacement_digest'
                ));
            END IF;

            SELECT * INTO prior FROM public.router_operations WHERE company_id = tenant AND scope_digest = cmd->>'scope_digest';
            IF FOUND THEN
                IF prior.company_id = tenant AND prior.project_id = project AND prior.principal_id = key_ref
                   AND prior.user_id = owner_id AND prior.model_id = chosen AND prior.endpoint = method
                   AND (prior.tariff->>'source' IS NOT DISTINCT FROM 'platform_free') = (free IS NOT NULL)
                   AND prior.cost_origin = payer AND prior.request_digest = cmd->>'request_digest'
                   AND prior.connection_revision = binding->>'connection_revision'
                   AND prior.selection_digest IS NOT DISTINCT FROM cmd->>'selection_digest'
                   AND prior.model_selection IS NOT DISTINCT FROM binding->'selection'
                THEN RETURN 'replay'; END IF;
                RETURN 'conflict';
            END IF;
            IF cmd->>'turn_attempt' IS NOT NULL AND (cmd->>'turn_attempt')::bigint > 0 THEN
                SELECT r.tariff INTO tariff_snapshot FROM public.router_operations r
                  WHERE r.company_id = tenant AND r.project_id = project
                  AND r.user_id = owner_id AND r.principal_id = key_ref AND r.state = 'rejected'
                  AND r.cost_origin = payer AND r.scope_digest = cmd->>'previous_scope'
                  AND r.selection_digest IS NULL
                  AND (r.tariff->>'source' IS NOT DISTINCT FROM 'platform_free') = (free IS NOT NULL);
                IF NOT FOUND THEN RETURN 'conflict'; END IF;
            ELSIF attempt > 0 THEN
                SELECT r.tariff INTO tariff_snapshot FROM public.router_operations r
                 WHERE r.company_id = tenant AND r.project_id = project AND r.principal_id = key_ref
                   AND r.user_id = owner_id AND r.model_id = aliases[attempt] AND r.endpoint = method
                   AND r.state = 'rejected' AND r.cost_origin = payer AND r.model_attempt = attempt - 1
                   AND r.scope_digest = cmd->>'previous_scope'
                   AND r.selection_digest = cmd->>'selection_digest'
                   AND r.request_digest = cmd->>'request_digest'
                   AND coalesce(r.parent_id,r.operation_id) = cmd->>'parent_id';
                IF NOT FOUND THEN RETURN 'conflict'; END IF;
            END IF;

            observed := clock_timestamp();
            midnight := date_trunc('day', observed, 'UTC');
            SELECT byok_daily_requests, managed_daily_limit_rub INTO quota, project_limit
              FROM public.router_project_limits WHERE company_id = tenant AND project_id = project;
            IF free IS NOT NULL THEN
                IF NOT managed OR p_digest IS NOT NULL OR method <> 'chat/completions'
                   OR cmd->>'turn_attempt' IS NULL
                THEN RETURN 'denied'; END IF;
                SELECT w.observed_at, w.retry_after INTO observed, delay
                  FROM public.router_free_window(
                    free->>'provider', (free#>>'{quota,requests_per_minute}')::bigint,
                    (free#>>'{quota,requests_per_day}')::bigint, (free#>>'{quota,project_requests_per_minute}')::bigint,
                    tenant, project
                  ) w;
                IF delay > 0 THEN RETURN 'wait:' || delay; END IF;
                delay := public.router_validate_free(free, chosen, NULL);
                IF delay < 0 OR (cmd->>'turn_exp')::bigint <= extract(epoch FROM clock_timestamp())
                    THEN RETURN 'denied'; END IF;
                IF delay > 0 THEN RETURN 'wait:' || delay; END IF;
                tariff_snapshot := jsonb_build_object('source','platform_free','provider',free->>'provider');
            ELSIF managed THEN
                terms := binding->'pricing';
                IF terms->>'plan' IS DISTINCT FROM account.tariff_plan::text THEN RETURN 'stale'; END IF;
                -- An explicit rejection can change the destination, never the currency or captured rate.
                IF (attempt > 0 OR (cmd->>'turn_attempt')::bigint > 0) AND (
                    tariff_snapshot IS NULL OR (tariff_snapshot->>'rub_per_usd' IS NOT NULL)
                        IS DISTINCT FROM (binding->>'maximum_usd' <> 'None')
                ) THEN RETURN 'conflict'; END IF;
                IF binding->>'maximum_usd' <> 'None' THEN
                    IF tariff_snapshot IS NULL THEN
                        SELECT * INTO fx FROM public.exchange_rates WHERE base_currency='USD' AND quote_currency='RUB'
                         ORDER BY fetched_at DESC LIMIT 1;
                        IF NOT FOUND OR fx.rate <= 0 OR fx.fetched_at > observed
                            OR fx.fetched_at < observed - make_interval(secs => (terms->>'max_age_seconds')::integer)
                        THEN RETURN 'stale'; END IF;
                        tariff_snapshot := jsonb_build_object(
                            'plan', terms->>'plan', 'multiplier', terms->>'multiplier', 'rate_id', fx.rate_id,
                            'rate_date', to_char(fx.effective_on,'YYYY-MM-DD'), 'rub_per_usd', fx.rate::text
                        );
                    END IF;
                    maximum := (binding->>'maximum_usd')::numeric * (tariff_snapshot->>'rub_per_usd')::numeric
                        * (tariff_snapshot->>'multiplier')::numeric;
                ELSE
                    IF tariff_snapshot IS NULL THEN tariff_snapshot := terms->'tariff'; END IF;
                    IF tariff_snapshot->>'input_rub' IS NULL OR method NOT IN (
                        'chat/completions','messages','responses','generateContent','streamGenerateContent'
                    ) THEN RETURN 'denied'; END IF;
                    maximum := (binding->>'maximum_token_rub')::numeric;
                END IF;
                tariff_snapshot := tariff_snapshot || jsonb_build_object(
                    'enforce_balance', (terms->>'enforce_balance')::boolean IS NOT FALSE
                );
                IF maximum IS NULL OR maximum < 0 OR scale(trim_scale(maximum)) > 28
                    OR maximum * power(10::numeric,scale(trim_scale(maximum))) > 79228162514264337593543950335
                THEN RETURN 'stale'; END IF;
                SELECT coalesce(sum(held_rub),0) INTO already_held FROM public.router_operations
                 WHERE company_id = tenant AND held_rub > 0;
                IF (terms->>'enforce_balance')::boolean IS NOT FALSE AND account.balance < maximum + already_held
                THEN RETURN 'funds'; END IF;
                IF account.monthly_budget > 0 AND
                    account.monthly_budget < account.current_month_spent + maximum + already_held
                THEN RETURN 'budget'; END IF;
                IF project_limit IS NOT NULL AND maximum + (
                    SELECT coalesce(sum(coalesce(charged_rub,0)+held_rub),0) FROM public.router_operations
                     WHERE company_id=tenant AND project_id=project
                       AND created_at>=midnight AND created_at<midnight+interval '24 hours'
                ) > project_limit THEN RETURN 'project_limit'; END IF;
                IF key_limit IS NOT NULL AND maximum + (
                    SELECT coalesce(sum(coalesce(charged_rub,0)+held_rub),0) FROM public.router_operations
                     WHERE company_id=tenant AND principal_id=key_ref
                       AND created_at>=midnight AND created_at<midnight+interval '24 hours'
                ) > key_limit THEN RETURN 'key_limit'; END IF;
            ELSIF quota IS NOT NULL THEN
                IF (SELECT count(*) FROM public.router_operations
                     WHERE company_id = tenant AND project_id = project AND cost_origin = 'company'
                       AND created_at >= midnight AND created_at < midnight + interval '24 hours') >= quota
                THEN RETURN 'quota'; END IF;
            END IF;
            IF p_digest IS NOT NULL AND public.router_key_access(p_digest, true) IS NULL THEN RETURN 'expired'; END IF;
            INSERT INTO public.router_operations (
                operation_id, company_id, project_id, user_id, principal_id, connection_revision,
                request_digest, scope_digest, endpoint, model_id, cost_origin, created_at, updated_at,
                network_path, parent_id, selection_digest, model_attempt, model_selection,
                reservation_id, held_rub, tariff
            ) VALUES (
                (cmd->>'operation_id')::uuid::text, tenant, project, owner_id, key_ref, binding->>'connection_revision',
                cmd->>'request_digest', cmd->>'scope_digest', method, chosen, payer, observed, observed,
                path || jsonb_build_object('settlement_digest', cmd->>'settlement_digest'),
                cmd->>'parent_id', cmd->>'selection_digest',
                CASE WHEN cardinality(aliases) > 1 THEN attempt END, binding->'selection',
                CASE WHEN managed THEN cmd->>'operation_id' END, maximum, tariff_snapshot
            );
            IF managed THEN
                RETURN jsonb_build_object('held', maximum::text, 'tariff', tariff_snapshot)::text;
            END IF;
            RETURN 'ok';
        END
        $$
    """)
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_admit_published(
            p_digest text, p_release text, p_scope text, p_epoch bigint, p_command text
        ) RETURNS text LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp SET lock_timeout = '350ms' AS $$
        DECLARE
            cmd jsonb;
            fresh record;
            principal jsonb;
            aliases text[];
            chosen text;
            method text;
            tenant text;
            project text;
            owner_id text;
            key_ref text;
            attempt integer;
            account public.companies%ROWTYPE;
            managed boolean;
        BEGIN
            IF octet_length(p_command) > 32768 OR p_command IS NOT JSON OBJECT WITH UNIQUE KEYS
                OR p_digest !~ '^[a-f0-9]{64}$' THEN RETURN 'denied'; END IF;
            cmd := p_command::jsonb;
            aliases := ARRAY(SELECT jsonb_array_elements_text(cmd->'aliases'));
            attempt := (cmd->>'attempt')::integer;
            chosen := aliases[attempt+1];
            method := cmd->>'method';
            IF chosen IS NULL OR cardinality(aliases) > 4 OR method IS NULL
                OR cardinality(aliases) <> (SELECT count(DISTINCT a) FROM unnest(aliases) a)
                OR cmd ? 'turn_attempt'
                OR (cardinality(aliases) > 1) <> (cmd->>'selection_digest' IS NOT NULL)
                OR (attempt > 0) <> (cmd->>'parent_id' IS NOT NULL)
            THEN RETURN 'denied'; END IF;

            -- Resolve ownership from the credential. No caller-supplied tenant or price.
            principal := public.router_key_access(p_digest, false);
            IF principal IS NULL THEN RETURN 'expired'; END IF;
            key_ref := principal->>'key_id';
            tenant := principal->>'company_id';
            owner_id := principal->>'created_by';
            project := principal->'policy'->>'project_id';
            PERFORM FROM public.api_keys WHERE key_id = key_ref FOR UPDATE;
            IF NOT FOUND THEN RETURN 'expired'; END IF;
            PERFORM FROM public.users u, public.company_grant_epochs e
             WHERE u.user_id = owner_id AND u.status = 'active' AND e.scope = p_scope
               AND e.revision = p_epoch AND e.pending = 0 AND NOT e.uncertain FOR SHARE OF u, e;
            IF NOT FOUND THEN RETURN 'denied'; END IF;
            SELECT * INTO account FROM public.companies WHERE company_id = tenant AND status = 'active' FOR UPDATE;
            IF NOT FOUND THEN RETURN 'denied'; END IF;
            PERFORM FROM public.router_catalogs WHERE key_id = key_ref AND release = p_release FOR SHARE;
            IF NOT FOUND THEN RETURN 'stale'; END IF;

            SELECT * INTO fresh FROM public.router_admission_context(p_digest, p_release, aliases, method);
            IF NOT FOUND THEN RETURN 'expired'; END IF;
            principal := fresh.snapshot::jsonb;
            IF fresh.changing IS DISTINCT FROM false OR fresh.epoch IS DISTINCT FROM p_epoch
               OR fresh.resource || '#' || fresh.principal IS DISTINCT FROM p_scope
               OR fresh.previous IS DISTINCT FROM (cmd->>'previous')::boolean
               OR principal->>'revision' IS DISTINCT FROM cmd->>'revision'
               OR principal->>'key_id' IS DISTINCT FROM key_ref
               OR principal->>'company_id' IS DISTINCT FROM tenant
               OR principal->>'created_by' IS DISTINCT FROM owner_id
               OR principal->'policy'->>'project_id' IS DISTINCT FROM project
               OR coalesce(principal->'policy'->>'billing_mode','') NOT IN ('managed','byok')
            THEN RETURN 'denied'; END IF;
            IF fresh.publication_id IS NULL OR fresh.publication_id IS DISTINCT FROM cmd->>'publication_id'
               OR EXISTS (
                   SELECT FROM unnest(aliases) a
                    WHERE (principal->'policy'->'grants'->a ? method) IS NOT TRUE
                       OR fresh.choices::jsonb->a->>'execution' IS NULL
                       OR coalesce(fresh.choices::jsonb->a->>'effective_mode','blocked') NOT IN (
                           'direct','direct_then_proxy','proxy','proxy_then_direct'
                       )
               ) THEN RETURN 'stale'; END IF;
            managed := principal->'policy'->>'billing_mode' = 'managed';
            RETURN public.router_reserve_published(
                p_release,p_epoch,cmd,account,key_ref,owner_id,project,managed,
                fresh.choices::jsonb->chosen,(principal->'policy'->>'daily_limit_rub')::numeric,p_digest
            );
        END
        $$
    """)
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_switch_route(p_operation text, path jsonb)
        RETURNS boolean LANGUAGE plpgsql VOLATILE STRICT SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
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
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_claim_replacement(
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

            RETURN public.router_switch_route(p_operation,path);
        END
        $$
    """)
    ctx.execute("""
        CREATE FUNCTION public.router_admit_turn(p_release text, request text, command text)
        RETURNS text LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp SET lock_timeout = '350ms' AS $$
        DECLARE
            intent jsonb;
            cmd jsonb;
            fresh jsonb;
            account public.companies%ROWTYPE;
            prior public.router_operations%ROWTYPE;
            witness jsonb;
            binding jsonb;
        BEGIN
            IF octet_length(command) > 32768 OR command IS NOT JSON OBJECT WITH UNIQUE KEYS
                OR octet_length(request) > 16384 OR request IS NOT JSON OBJECT WITH UNIQUE KEYS THEN RETURN 'denied'; END IF;
            intent := request::jsonb;
            cmd := command::jsonb;
            fresh := public.router_turn_context(p_release,intent,true);
            binding := fresh->'binding';
            IF fresh IS NULL OR fresh->'publication_id' IS DISTINCT FROM cmd->'publication_id'
               OR fresh->'epochs' IS DISTINCT FROM cmd->'epochs'
               OR binding->>'execution' IS NULL
               OR coalesce(intent->>'principal','') = ''
               OR binding->>'connection_revision' IS DISTINCT FROM cmd->>'connection_revision'
               OR coalesce(binding->>'effective_mode','blocked') NOT IN ('direct','proxy','direct_then_proxy','proxy_then_direct')
            THEN RETURN 'denied'; END IF;
            IF (binding ? 'free') IS DISTINCT FROM (intent#>'{selector,free_pool}' = 'true'::jsonb)
                OR (binding ? 'free' AND binding#>>'{free,provider}' IS DISTINCT FROM intent#>>'{selector,provider}') THEN RETURN 'denied'; END IF;
            cmd := cmd || jsonb_build_object('turn_exp',intent->'exp');
            IF cmd ? 'alternate' THEN
                SELECT * INTO prior FROM public.router_operations r WHERE r.operation_id = cmd->>'operation_id'
                    AND r.company_id = intent->>'company' AND r.project_id = fresh->>'project'
                    AND r.user_id = intent->>'actor' AND r.principal_id = intent->>'principal'
                    AND r.endpoint = intent->>'method' AND r.model_id = intent#>>'{selector,model}'
                    AND r.request_digest = cmd->>'request_digest'
                    AND r.connection_revision = binding->>'connection_revision' AND r.state = 'admitted'
                    AND r.receipt IS NULL AND r.pending_receipt IS NULL FOR UPDATE;
                IF NOT FOUND THEN RETURN 'denied'; END IF;
                witness := prior.network_path->'replacement_grant';
                IF witness->>'proof_digest' IS DISTINCT FROM encode(sha256(convert_to(cmd->>'proof', 'UTF8')), 'hex')
                   OR witness->>'release' IS DISTINCT FROM p_release
                   OR witness->'publication_id' IS DISTINCT FROM fresh->'publication_id'
                   OR prior.network_path->'can_replace' IS DISTINCT FROM 'true'::jsonb
                   OR cmd->>'alternate' IS DISTINCT FROM (CASE WHEN prior.network_path->>'alternate_direct' = 'true'
                                                    THEN 'direct' ELSE prior.network_path->>'alternate_proxy' END)
                THEN RETURN 'denied'; END IF;
                IF binding ? 'free' THEN
                    -- Revalidate the actual allowance. This operation already owns its single window entry.
                    PERFORM FROM public.router_free_window(binding#>>'{free,provider}',NULL,NULL,NULL,
                                                          prior.company_id,prior.project_id);
                    IF public.router_validate_free(binding->'free',prior.model_id,prior.operation_id) <> 0
                       OR (intent->>'exp')::bigint <= extract(epoch FROM clock_timestamp())
                    THEN RETURN 'denied'; END IF;
                END IF;
                IF public.router_switch_route(prior.operation_id,prior.network_path) THEN RETURN 'ok'; END IF;
                RETURN 'denied';
            END IF;
            IF cmd->'aliases' IS DISTINCT FROM jsonb_build_array(intent#>>'{selector,model}')
               OR cmd->'method' IS DISTINCT FROM intent->'method' OR cmd->'attempt' IS DISTINCT FROM '0'::jsonb
               OR cmd->>'parent_id' IS NOT NULL OR cmd->>'selection_digest' IS NOT NULL
               OR cmd->'turn_attempt' IS DISTINCT FROM intent->'attempt'
               OR coalesce(cmd->>'turn_attempt','') !~ '^[0-9]{1,10}$'
               OR ((cmd->>'turn_attempt')::bigint > 0) <> (cmd->>'previous_scope' IS NOT NULL)
            THEN RETURN 'denied'; END IF;
            SELECT * INTO STRICT account FROM public.companies WHERE company_id = intent->>'company';
            RETURN public.router_reserve_published(
                p_release,0,cmd,account,intent->>'principal',intent->>'actor',fresh->>'project',
                intent#>>'{selector,cost_origin}' = 'platform',binding,NULL,NULL
            );
        END
        $$
    """)
    # Extend the existing receipt writer. Preserve the role, settlement proof and all amount checks.
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_finish_published(body text, proof text, result text, amount text)
        RETURNS boolean LANGUAGE plpgsql STRICT SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp SET lock_timeout = '350ms' AS $$
        DECLARE
            evidence jsonb;
            op public.router_operations%ROWTYPE;
            account public.companies%ROWTYPE;
            binding text;
            wire text;
            charge numeric;
            usage_ref text;
            final_state text := result;
            free_provider text;
            switched boolean;
            through_proxy boolean;
        BEGIN
            IF octet_length(body) NOT BETWEEN 1 AND 8192 OR body IS NOT JSON OBJECT WITH UNIQUE KEYS
                OR proof !~ '^[a-f0-9]{64}$' OR result NOT IN ('settled','rejected','reconciliation')
                OR (result='settled' AND amount<>'' AND amount !~ '^[0-9]{1,60}([.][0-9]{1,120})?$')
                OR (result<>'settled' AND amount<>'') THEN RETURN false; END IF;
            evidence := body::jsonb;
            IF NOT (evidence ?& ARRAY['operation_id','outcome','usage'])
                OR evidence - ARRAY[
                    'operation_id','outcome','usage','proxy_attempt','proxy_connect_us','proxy_connect_failed','provider_retry_after'
                ] <> '{}'::jsonb
                OR (evidence ? 'proxy_attempt' AND coalesce(evidence->>'proxy_attempt','') NOT IN ('not_sent','replacement'))
                OR (evidence ? 'proxy_connect_us' AND coalesce(evidence->>'proxy_connect_us','') !~ '^[0-9]{1,12}$')
                OR (evidence ? 'proxy_connect_failed' AND evidence->'proxy_connect_failed'<>'true'::jsonb)
                OR (evidence ? 'proxy_connect_failed' AND evidence ? 'proxy_connect_us')
                OR jsonb_typeof(evidence->'operation_id') <> 'string'
                OR coalesce(evidence->>'outcome','') NOT IN ('completed','rejected','unknown')
                OR (result='settled' AND (evidence->>'outcome'<>'completed'
                    OR jsonb_typeof(evidence->'usage')<>'object'))
                OR (result='rejected' AND (evidence->>'outcome'<>'rejected' OR evidence->'usage'<>'null'::jsonb))
            THEN RETURN false; END IF;
            binding := encode(sha256(convert_to(proof,'UTF8')),'hex');
            SELECT c.* INTO account FROM public.companies c JOIN public.router_operations r USING (company_id)
             WHERE r.operation_id=evidence->>'operation_id'
               AND r.network_path->>'settlement_digest'=binding
             FOR UPDATE OF c;
            IF NOT FOUND THEN RETURN false; END IF;
            SELECT * INTO op FROM public.router_operations
             WHERE operation_id=evidence->>'operation_id' AND company_id=account.company_id
               AND network_path->>'settlement_digest'=binding FOR UPDATE;
            IF NOT FOUND THEN RETURN false; END IF;
            IF op.tariff->>'source'='platform_free' THEN
                free_provider := nullif(op.tariff->>'provider','');
                IF free_provider IS NULL OR op.endpoint <> 'chat/completions' OR op.cost_origin <> 'platform'
                   OR op.held_rub<>0 OR op.reservation_id IS NULL OR amount<>''
                THEN RETURN false; END IF;
                -- A lost switch response may leave only the first failed connection observed.
                switched := op.network_path->>'failed_proxy' IS NOT NULL OR
                            op.network_path->'failed_direct' IS NOT DISTINCT FROM 'true'::jsonb;
                through_proxy := op.network_path->>'proxy' IS NOT NULL;
                IF evidence->>'proxy_attempt' = 'not_sent' THEN
                    IF result <> 'rejected' OR evidence ? 'provider_retry_after'
                       OR (NOT switched AND op.network_path->'can_replace' IS DISTINCT FROM 'true'::jsonb)
                    THEN RETURN false; END IF;
                    IF switched THEN through_proxy := op.network_path->>'failed_proxy' IS NOT NULL; END IF;
                    IF through_proxy IS DISTINCT FROM (evidence ? 'proxy_connect_failed') THEN RETURN false; END IF;
                ELSIF switched IS DISTINCT FROM (evidence->>'proxy_attempt' IS NOT DISTINCT FROM 'replacement')
                THEN RETURN false; END IF;
                IF (NOT through_proxy AND evidence ?| ARRAY['proxy_connect_us','proxy_connect_failed'])
                   OR (evidence ? 'proxy_connect_failed' AND result <> 'rejected')
                THEN RETURN false; END IF;
                IF evidence ? 'provider_retry_after' AND (
                    result<>'rejected' OR jsonb_typeof(evidence->'provider_retry_after')<>'number'
                    OR evidence->>'provider_retry_after' !~ '^[1-9][0-9]{0,4}$'
                    OR (evidence->>'provider_retry_after')::numeric>86400
                ) THEN RETURN false; END IF;
                IF result='settled' THEN
                    IF jsonb_typeof(evidence#>'{usage,cost}') IS DISTINCT FROM 'number'
                       OR (evidence#>>'{usage,cost}')::numeric<>0 THEN RETURN false; END IF;
                    amount := '0';
                END IF;
            ELSIF evidence ? 'provider_retry_after' THEN RETURN false;
            ELSIF op.cost_origin='company' THEN
                IF amount<>'' OR op.reservation_id IS NOT NULL OR op.tariff IS NOT NULL OR op.held_rub<>0
                THEN RETURN false; END IF;
                IF NOT (jsonb_strip_nulls(op.network_path) ?| ARRAY['proxy','replacement_grant']) THEN
                    RETURN public.router_finish_byok(body,proof,result);
                END IF;
                IF result='settled' THEN amount := '0'; END IF;
            ELSIF op.cost_origin<>'platform' OR op.reservation_id IS DISTINCT FROM op.operation_id OR op.tariff IS NULL
            THEN RETURN false; END IF;
            evidence := jsonb_strip_nulls(evidence);
            IF evidence->'usage' ? 'cost' THEN
                IF jsonb_typeof(evidence->'usage'->'cost')<>'number' THEN RETURN false; END IF;
                evidence := jsonb_set(evidence, '{usage,cost}', to_jsonb(body::json #>> '{usage,cost}'));
            END IF;
            wire := encode(sha256(convert_to(body,'UTF8')),'hex');
            charge := nullif(amount,'')::numeric;
            IF op.receipt IS NOT NULL THEN
                RETURN op.receipt_wire_digest IS NOT DISTINCT FROM wire
                   AND ((op.state=result AND op.charged_rub IS NOT DISTINCT FROM charge)
                        OR (op.state='reconciliation' AND op.charged_rub IS NULL));
            END IF;
            IF NOT (op.state='admitted' OR (op.state='reconciliation' AND op.review_stage>0))
               OR (op.pending_receipt IS NOT NULL AND op.pending_receipt<>body)
               OR op.usage_id IS NOT NULL OR op.charged_rub IS NOT NULL
            THEN RETURN false; END IF;
            IF free_provider IS NOT NULL AND result='reconciliation' AND (evidence#>>'{usage,cost}')::numeric>0 THEN
                UPDATE public.ai_models SET free_policy='charge_review'
                 WHERE provider=free_provider AND model_id=op.model_id;
            END IF;
            IF result='settled' THEN
                IF charge IS NULL OR charge>op.held_rub THEN RETURN false; END IF;
                IF charge>0 AND ((account.monthly_budget>0 AND account.current_month_spent + charge > account.monthly_budget)
                   OR ((op.tariff->>'enforce_balance')::boolean IS NOT FALSE AND account.balance < (
                        SELECT coalesce(sum(r.held_rub),0) FROM public.router_operations r
                         WHERE r.company_id=op.company_id AND r.held_rub>0
                   ))
                   OR EXISTS (
                        SELECT FROM unnest(ARRAY[charge, account.balance-charge, account.current_month_spent+charge]) n
                         WHERE scale(trim_scale(n))>28
                            OR abs(n)*power(10::numeric,scale(trim_scale(n)))>79228162514264337593543950335
                   ))
                THEN
                    final_state := 'reconciliation';
                    charge := NULL;
                ELSE
                    usage_ref := public.router_add_usage(op,amount,NULL,evidence,NULL);
                    IF usage_ref IS NULL THEN RETURN false; END IF;
                    IF charge>0 THEN
                        INSERT INTO public.balance_entries(
                            entry_id, company_id, position, kind, reference, actor_id, delta,
                            balance_after, spent_after, period_start, created_at
                        ) VALUES (
                            gen_random_uuid()::text, account.company_id, account.balance_version+1, 'usage',
                            usage_ref, op.user_id, -charge, account.balance-charge, account.current_month_spent+charge,
                            account.billing_period_start, clock_timestamp()
                        );
                    END IF;
                END IF;
            END IF;
            UPDATE public.router_operations SET
                state=final_state, receipt=evidence, receipt_wire_digest=wire,
                usage_id=usage_ref, charged_rub=charge, held_rub=CASE WHEN final_state='reconciliation' THEN held_rub ELSE 0 END,
                pending_receipt=NULL, receipt_proof=NULL, receipt_retry_at=NULL, updated_at=clock_timestamp()
             WHERE operation_id=op.operation_id;
            RETURN true;
        END
        $$
    """)
    for signature in (
        "router_validate_free(jsonb,text,text)",
        "router_turn_context(text,jsonb,boolean)", "router_turn_probe(text)",
        "router_turn_lookup(text,text)", "router_admit_turn(text,text,text)",
        "router_reserve_published(text,bigint,jsonb,public.companies,text,text,text,boolean,jsonb,numeric,text)",
        "router_switch_route(text,jsonb)",
    ):
        ctx.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    # The application entry points are backwards compatible. Keep their internal helpers.
    ctx.execute("DROP FUNCTION public.router_admit_turn(text,text,text)")
    ctx.execute("DROP FUNCTION public.router_turn_lookup(text,text)")
    ctx.execute("DROP FUNCTION public.router_turn_probe(text)")
    ctx.execute("DROP FUNCTION public.router_turn_context(text,jsonb,boolean)")
    ctx.execute("DROP TABLE public.router_turn_publications")
    ctx.execute("DROP FUNCTION IF EXISTS public.router_validate_free(jsonb,text,text)")
    ctx.execute("DROP FUNCTION IF EXISTS public.router_free_model_version(public.ai_models)")
    ctx.execute("DROP FUNCTION IF EXISTS public.router_free_pauses(jsonb)")
    ctx.execute("DROP FUNCTION IF EXISTS public.router_free_since(text,timestamptz,text)")
    ctx.execute("DROP TABLE IF EXISTS public.router_free_observations")
