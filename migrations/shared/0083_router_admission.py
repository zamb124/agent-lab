"""One-shot admission on a sealed publication. Only the identity login may claim a dispatch."""

from oxyde.migrations import MigrationContext

depends_on = "0082_router_receipt_scope"

_SIGNATURE = "public.router_admit_published(text,text,text,bigint,text)"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    # The catalog stamp already tracks changes to tenant and System configuration.
    # Bump its existing versions also when a token rate or a plan changes.
    ctx.execute("""
        CREATE OR REPLACE FUNCTION public.router_price_changed() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            keys text[];
        BEGIN
            IF TG_OP = 'TRUNCATE' THEN keys := ARRAY['catalog:reset'];
            ELSE keys := ARRAY[
                'company:' || coalesce(nullif(OLD.company_id,''),'system'),
                'company:' || coalesce(nullif(NEW.company_id,''),'system')
            ]; END IF;
            INSERT INTO public.router_catalog_versions AS v (dependency, generation)
              SELECT DISTINCT d, 1 FROM unnest(keys) d ORDER BY d
              ON CONFLICT (dependency) DO UPDATE SET generation = v.generation + 1;
            RETURN NULL;
        END
        $$
    """)
    ctx.execute("""
        CREATE OR REPLACE TRIGGER router_price_changed AFTER INSERT OR UPDATE OR DELETE
        ON public.billing_resource_prices FOR EACH ROW EXECUTE FUNCTION public.router_price_changed()
    """)
    ctx.execute("""
        CREATE OR REPLACE TRIGGER router_price_reset AFTER TRUNCATE
        ON public.billing_resource_prices FOR EACH STATEMENT EXECUTE FUNCTION public.router_price_changed()
    """)
    ctx.execute("""
        CREATE OR REPLACE TRIGGER router_plan_changed AFTER UPDATE OF tariff_plan ON public.companies
        FOR EACH ROW WHEN (OLD.tariff_plan IS DISTINCT FROM NEW.tariff_plan)
        EXECUTE FUNCTION public.router_price_changed()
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
            binding jsonb;
            path jsonb;
            aliases text[];
            chosen text;
            method text;
            tenant text;
            project text;
            owner_id text;
            key_ref text;
            attempt integer;
            prior public.router_operations%ROWTYPE;
            quota bigint;
            account public.companies%ROWTYPE;
            payer text;
            managed boolean;
            terms jsonb;
            tariff_snapshot jsonb;
            maximum numeric := 0;
            already_held numeric;
            project_limit numeric;
            key_limit numeric;
            fx public.exchange_rates%ROWTYPE;
            observed timestamptz;
            midnight timestamptz;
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
                OR coalesce(cmd->>'scope_digest','') !~ '^[a-f0-9]{64}$'
                OR coalesce(cmd->>'request_digest','') !~ '^[a-f0-9]{64}$'
                OR coalesce(cmd->>'origin','') !~ '^[a-f0-9]{64}$'
                OR coalesce(cmd->>'settlement_digest','') !~ '^[a-f0-9]{64}$'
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
            payer := CASE WHEN managed THEN 'platform' ELSE 'company' END;
            binding := fresh.choices::jsonb -> chosen;
            path := jsonb_strip_nulls(binding->'path');
            IF binding->>'connection_revision' IS DISTINCT FROM cmd->>'connection_revision'
               OR path->>'origin' IS DISTINCT FROM cmd->>'origin'
               OR coalesce(path->>'network','') !~ '^[a-f0-9]{64}$'
               OR (path->>'can_replace')::boolean IS DISTINCT FROM (cmd->>'replacement_digest' IS NOT NULL)
            THEN RETURN 'stale'; END IF;
            IF path->>'can_replace' = 'true' THEN
                IF cmd->>'replacement_digest' !~ '^[a-f0-9]{64}$' THEN RETURN 'denied'; END IF;
                path := path || jsonb_build_object('replacement_grant', jsonb_build_object(
                    'release',p_release,'publication_id',fresh.publication_id,'epoch',p_epoch,
                    'previous',fresh.previous,'revision',principal->'revision','proof_digest',cmd->>'replacement_digest'
                ));
            END IF;

            SELECT * INTO prior FROM public.router_operations WHERE company_id = tenant AND scope_digest = cmd->>'scope_digest';
            IF FOUND THEN
                IF prior.company_id = tenant AND prior.project_id = project AND prior.principal_id = key_ref
                   AND prior.user_id = owner_id AND prior.model_id = chosen AND prior.endpoint = method
                   AND prior.cost_origin = payer AND prior.request_digest = cmd->>'request_digest'
                   AND prior.connection_revision = binding->>'connection_revision'
                   AND prior.selection_digest IS NOT DISTINCT FROM cmd->>'selection_digest'
                   AND prior.model_selection IS NOT DISTINCT FROM binding->'selection'
                THEN RETURN 'replay'; END IF;
                RETURN 'conflict';
            END IF;
            IF attempt > 0 THEN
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
            IF managed THEN
                terms := binding->'pricing';
                IF terms->>'plan' IS DISTINCT FROM account.tariff_plan::text THEN RETURN 'stale'; END IF;
                IF binding->>'maximum_usd' <> 'None' THEN
                    IF attempt = 0 THEN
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
                    IF attempt = 0 THEN tariff_snapshot := terms->'tariff'; END IF;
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
                key_limit := (principal->'policy'->>'daily_limit_rub')::numeric;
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
            IF public.router_key_access(p_digest, true) IS NULL THEN RETURN 'expired'; END IF;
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
    ctx.execute(f"REVOKE ALL ON FUNCTION {_SIGNATURE} FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute(f"DROP FUNCTION {_SIGNATURE}")
        ctx.execute("DROP TRIGGER router_plan_changed ON public.companies")
        ctx.execute("DROP TRIGGER router_price_reset ON public.billing_resource_prices")
        ctx.execute("DROP TRIGGER router_price_changed ON public.billing_resource_prices")
        ctx.execute("DROP FUNCTION public.router_price_changed()")
