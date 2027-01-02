"""Publish retrieval and speech policy. Share turn authority, settlement and the durable journal."""

from oxyde.migrations import MigrationContext

depends_on = "0088_local_chat"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("ALTER FUNCTION public.router_local_turn(text,jsonb) RENAME TO router_local_chat")
    ctx.execute("""
        CREATE FUNCTION public.router_local_turn(p_release text, intent jsonb)
        RETURNS public.router_turn_publications LANGUAGE plpgsql VOLATILE STRICT
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            pub public.router_turn_publications%ROWTYPE;
            choice jsonb;
            policy jsonb;
            model public.inference_models%ROWTYPE;
            sel jsonb := intent->'selector';
            guest jsonb := intent->'publication';
            tenant text := intent->>'company';
            method text := intent->>'method';
        BEGIN
            IF method NOT IN ('embeddings','rerank','audio/transcriptions','audio/speech','audio/vad','audio/vad/stream','balance') THEN
                RETURN public.router_local_chat(p_release,intent);
            END IF;
            -- One fenced set of approved endpoints per tenant. A matching
            -- selector only chooses the sealed binding, never the actor.
            IF sel->>'connection'=':units' THEN
                IF guest IS NOT NULL OR method IN ('audio/vad','audio/vad/stream')
                   OR intent->>'actor' IS DISTINCT FROM intent->>'executor'
                   OR sel->>'provider'='inference' OR sel->>'model'='byok'
                   OR (intent->>'purpose'='cache' AND method<>'rerank')
                   OR (method='balance' AND (tenant='system' OR sel->>'cost_origin' IS DISTINCT FROM 'company'
                       OR intent->>'purpose' IS DISTINCT FROM 'balance'))
                THEN RETURN NULL; END IF;
                SELECT * INTO pub FROM public.router_turn_publications
                 WHERE release=p_release AND company_id=tenant AND target_id=':units';
                IF NOT FOUND THEN RETURN NULL; END IF;
                BEGIN
                    SELECT c INTO STRICT choice FROM jsonb_array_elements(pub.bindings->method) c
                      WHERE c->'model'=sel->'model' AND c->'provider'=sel->'provider'
                        AND c->'cost_origin'=sel->'cost_origin'
                        AND (sel->>'generation' IS NULL OR (method='rerank' AND c->'generation'=sel->'generation'));
                EXCEPTION WHEN no_data_found OR too_many_rows THEN RETURN NULL;
                END;
                pub.executor := intent->>'actor';
                pub.bindings := jsonb_build_object(method,choice);
                RETURN pub;
            END IF;
            IF method='balance' THEN RETURN NULL; END IF;
            SELECT p.policy->'units', p.publication_id INTO policy, pub.publication_id
              FROM public.router_local_policies p WHERE p.release=p_release FOR SHARE;
            IF NOT FOUND OR policy IS NULL OR tenant !~ '^[A-Za-z0-9._~+@*-]+$' OR tenant='*'
               OR sel->>'provider' IS DISTINCT FROM 'inference'
               OR sel->>'model'='byok' OR intent->>'actor' IS DISTINCT FROM intent->>'executor'
               OR intent->>'purpose' NOT IN ('cache','execute')
               OR (method <> 'rerank' AND (guest IS NOT NULL OR sel->>'generation' IS NOT NULL
                                            OR intent->>'purpose'='cache'))
            THEN RETURN NULL; END IF;
            pub.project_id := policy->>'project';
            pub.executor := intent->>'actor';
            IF guest IS NOT NULL THEN
                SELECT d->>'user_id' INTO pub.executor FROM jsonb_array_elements(policy->'delegates') d
                 WHERE d->>'company_id'=tenant AND d->'flow_id'=sel->'scope'
                   AND d->'branch_id'=guest->'branch_id' AND d->'embed_id'=guest->'embed_id'
                   AND d->'issuer'=guest->'issuer' AND d->>'project_id'=pub.project_id;
                IF NOT FOUND THEN RETURN NULL; END IF;
            END IF;
            SELECT * INTO model FROM public.inference_models WHERE api_model_id=sel->>'model' FOR SHARE;
            IF NOT FOUND OR model.kind IS DISTINCT FROM (CASE method
                WHEN 'embeddings' THEN 'embedding' WHEN 'rerank' THEN 'rerank'
                WHEN 'audio/speech' THEN 'tts' WHEN 'audio/transcriptions' THEN 'stt'
                WHEN 'audio/vad' THEN 'vad' WHEN 'audio/vad/stream' THEN 'vad' END)
               OR model.status <> 'ready' OR model.ready_until IS NULL OR model.ready_until <= clock_timestamp()
               OR coalesce(model.generation,'')='' OR coalesce(model.artifact_revision,'')=''
               OR (sel->>'generation' IS NOT NULL AND sel->>'generation' <> model.generation)
            THEN RETURN NULL; END IF;
            pub.resource := 'company:' || tenant;
            pub.selector := sel;
            pub.bindings := jsonb_build_object(method,jsonb_build_object(
                'generation', model.generation, 'revision', model.artifact_revision, 'path', policy->'path', 'kind',model.kind
            ));
            RETURN pub;
        END
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_local_turn(text,jsonb) FROM PUBLIC")
    ctx.execute("""
        CREATE FUNCTION public.router_valid_rates(rates jsonb) RETURNS boolean
        LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
            SELECT jsonb_typeof(rates->'multipliers')='object'
               AND jsonb_typeof(rates->'defaults')='object'
               AND jsonb_typeof(rates->'enforce')='boolean'
               AND jsonb_typeof(rates->'exempt')='array'
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_valid_rates(jsonb) FROM PUBLIC")
    ctx.execute("""
        CREATE FUNCTION public.router_admit_units(p_release text, request text, command text)
        RETURNS text LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp SET lock_timeout = '350ms' AS $$
        DECLARE
            intent jsonb := request::jsonb;
            cmd jsonb := command::jsonb;
            fresh jsonb;
            method text := intent->>'method';
            model text := intent#>>'{selector,model}';
            tenant text := intent->>'company';
            actor text := intent->>'actor';
            op text := cmd->>'operation_id';
            units jsonb := intent->'units';
            tariff jsonb;
            account public.companies%ROWTYPE;
            binding jsonb;
            settings jsonb;
            kind text;
            local_model boolean := intent#>>'{selector,provider}'='inference';
            managed boolean;
            meter text;
            item text;
            resource text;
            base numeric;
            factor numeric;
            unit_rate numeric := 0;
            enforce boolean := true;
        BEGIN
            -- Company account inspection requires the same authorization fence
            -- but can never reserve funds or create a model execution.
            IF method='balance' AND intent->>'purpose'='balance' AND NOT local_model THEN
                fresh := public.router_turn_context(p_release,intent,true);
                IF fresh IS NOT NULL AND fresh = cmd->'witness' THEN RETURN 'ok'; END IF;
                RETURN 'denied';
            END IF;
            IF coalesce(method,'') NOT IN ('embeddings','rerank','audio/transcriptions','audio/speech','audio/vad','audio/vad/stream')
               OR (NOT local_model AND intent#>>'{selector,connection}' IS DISTINCT FROM ':units')
               OR coalesce(intent->>'purpose','') NOT IN ('execute','cache')
               OR cmd->>'operation_id' IS NULL OR op::uuid::text <> op
            THEN RETURN 'denied'; END IF;
            fresh := public.router_turn_context(p_release,intent,true);
            IF fresh IS NULL OR fresh IS DISTINCT FROM cmd->'witness' THEN RETURN 'denied'; END IF;
            -- Checking a cache entry must not create a billable operation.
            IF intent->>'purpose'='cache' THEN RETURN 'ok'; END IF;
            IF coalesce(cmd->>'scope_digest','') !~ '^[a-f0-9]{64}$'
               OR coalesce(intent->>'digest','') !~ '^[a-f0-9]{64}$'
               OR coalesce(cmd->>'settlement_digest','') !~ '^[a-f0-9]{64}$'
               OR jsonb_typeof(units) IS DISTINCT FROM 'number' OR units::text !~ '^[0-9]{1,10}$'
               OR units::bigint > 2147483647 THEN RETURN 'denied'; END IF;
            SELECT * INTO STRICT account FROM public.companies WHERE company_id=tenant;
            binding := fresh->'binding';
            kind := binding->>'kind';
            managed := local_model OR binding->>'cost_origin'='platform';
            IF kind IS NULL OR kind NOT IN ('tts','stt','vad','embedding','rerank')
               OR (kind='vad' AND units::bigint<>1) OR managed IS NULL
            THEN RETURN 'denied'; END IF;
            meter := CASE WHEN local_model THEN 'inference'
                       WHEN binding->>'provider'='cloud_ru' AND kind IN ('stt','tts') THEN 'cloud_ru'
                       ELSE 'external' END;
            item := CASE kind WHEN 'embedding' THEN '*' WHEN 'rerank' THEN model ELSE meter END;
            resource := CASE WHEN managed THEN kind || ':' || item ELSE meter || ':byok' END;
            IF managed AND NOT (local_model AND kind IN ('embedding','rerank')) THEN
                SELECT policy#>'{units,rates}' INTO settings FROM public.router_local_policies
                 WHERE release=p_release AND policy#>>'{units,project}'=fresh->>'project' FOR SHARE;
                IF public.router_valid_rates(settings) IS NOT TRUE THEN RETURN 'stale'; END IF;
                -- Resolve each slot independently. An exact platform rate beats
                -- a wildcard tenant rate, including an explicit zero.
                SELECT coalesce(
                    max(p.amount::text) FILTER (WHERE p.company_id=tenant AND p.resource_name=item),
                    max(p.amount::text) FILTER (WHERE p.company_id='' AND p.resource_name=item),
                    settings#>>ARRAY['defaults',kind,item],
                    max(p.amount::text) FILTER (WHERE p.company_id=tenant AND p.resource_name='*'),
                    max(p.amount::text) FILTER (WHERE p.company_id='' AND p.resource_name='*'),
                    settings#>>ARRAY['defaults',kind,'*']
                )::numeric INTO base
                FROM public.billing_resource_prices p
                WHERE p.company_id IN (tenant,'') AND p.category=kind AND p.resource_name IN (item,'*');
                factor := coalesce(settings#>>ARRAY['multipliers',account.tariff_plan::text,kind,item],
                                   settings#>>ARRAY['multipliers',account.tariff_plan::text,kind,'*'],'1')::numeric;
                IF base IS NULL OR base < 0 OR factor < 0
                   OR base >= 'Infinity'::numeric OR factor >= 'Infinity'::numeric THEN RETURN 'stale'; END IF;
                unit_rate := trim_scale(base*factor);
                enforce := (settings->>'enforce')::boolean AND NOT (settings->'exempt' ? tenant);
            END IF;
            tariff := jsonb_build_object(
                'source','inference', 'unit_rub',unit_rate::text, 'units',units, 'resource',resource
            );
            binding := binding || jsonb_build_object('connection_revision',binding->>'generation',
                'pricing',jsonb_build_object('plan',account.tariff_plan::text,'enforce_balance',enforce),
                'unit_tariff',tariff);
            cmd := jsonb_build_object('operation_id',op,'scope_digest',cmd->>'scope_digest',
                'request_digest',intent->>'digest','settlement_digest',cmd->>'settlement_digest',
                'connection_revision',binding->>'generation','origin',binding#>>'{path,origin}',
                'attempt',0,'aliases',jsonb_build_array(model),'method',method);
            IF (intent->>'exp')::bigint <= extract(epoch FROM clock_timestamp()) THEN RETURN 'denied'; END IF;
            RETURN public.router_reserve_published(p_release,0,cmd,account,'inference:' || actor,actor,
                                                    fresh->>'project',managed,binding,NULL,NULL);
        EXCEPTION WHEN unique_violation THEN RETURN 'conflict';
        END
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_admit_units(text,text,text) FROM PUBLIC")
    ctx.execute("""
        CREATE FUNCTION public.router_local_probe(p_release text) RETURNS boolean
        LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT EXISTS (
                SELECT 1 FROM public.router_local_policies
                 WHERE release=p_release AND length(policy#>>'{units,project}')>0
                   AND public.router_valid_rates(policy#>'{units,rates}')
                   AND jsonb_typeof(policy#>'{units,delegates}')='array'
                   AND jsonb_typeof(policy#>'{units,path}')='object'
            )
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_local_probe(text) FROM PUBLIC")
    ctx.execute(_reserve(local=True))
    ctx.execute(_finish(local=True))
    _receipts(ctx, units=True)


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    _receipts(ctx, units=False)
    ctx.execute(_finish(local=False))
    ctx.execute(_reserve(local=False))
    ctx.execute("DROP FUNCTION public.router_local_probe(text)")
    ctx.execute("DROP FUNCTION public.router_admit_units(text,text,text)")
    ctx.execute("DROP FUNCTION IF EXISTS public.router_valid_rates(jsonb)")
    ctx.execute("DROP FUNCTION public.router_local_turn(text,jsonb)")
    ctx.execute("ALTER FUNCTION public.router_local_chat(text,jsonb) RENAME TO router_local_turn")


def _finish(*, local: bool) -> str:
    fields = ",'inference_units'" if local else ""
    # A previous age alert for a healthy long-running stream must not
    # suppress delivery of the interruption to the review queue.
    interruption = '''
                review_stage=CASE WHEN op.endpoint='audio/vad/stream' AND final_state='reconciliation'
                                  THEN 0 ELSE op.review_stage END,''' if local else ""
    tokens = " AND NOT (evidence ? 'inference_units')" if local else ""
    units = """
            IF op.tariff->>'source'='inference' THEN
                IF op.endpoint NOT IN ('embeddings','rerank','audio/transcriptions','audio/speech','audio/vad','audio/vad/stream')
                   OR (op.cost_origin='platform' AND op.reservation_id IS DISTINCT FROM op.operation_id)
                   OR (op.cost_origin='company' AND (op.reservation_id IS NOT NULL OR op.held_rub<>0
                        OR op.tariff->>'unit_rub' IS DISTINCT FROM '0' OR op.tariff->>'resource' NOT IN ('external:byok','cloud_ru:byok')))
                   OR evidence->'usage' IS DISTINCT FROM 'null'::jsonb
                   OR evidence ? 'provider_retry_after'
                   OR (evidence ? 'proxy_attempt' AND (evidence->>'proxy_attempt'<>'replacement'
                        OR (op.network_path->>'alternate_proxy' IS NULL AND op.network_path->'alternate_direct' IS DISTINCT FROM 'true'::jsonb)))
                   OR (evidence ?| ARRAY['proxy_connect_us','proxy_connect_failed'] AND
                       CASE WHEN evidence ? 'proxy_attempt' THEN op.network_path->>'alternate_proxy' IS NULL
                            ELSE op.network_path->>'proxy' IS NULL END)
                   OR (evidence ? 'proxy_connect_failed' AND result<>'rejected')
                   OR (result='rejected' AND evidence ? 'inference_units')
                THEN RETURN false; END IF;
                IF result='settled' THEN
                    IF evidence->'inference_units' IS DISTINCT FROM op.tariff->'units'
                       OR jsonb_typeof(evidence->'inference_units') IS DISTINCT FROM 'number'
                    THEN RETURN false; END IF;
                    IF (op.tariff->>'unit_rub')::numeric=0 THEN
                        IF op.held_rub<>0 OR amount<>'' THEN RETURN false; END IF;
                        amount := '0';
                    ELSIF amount='' OR amount::numeric<>op.held_rub
                       OR amount::numeric<>(op.tariff->>'unit_rub')::numeric * (op.tariff->>'units')::numeric
                       OR op.cost_origin<>'platform' THEN RETURN false;
                    END IF;
                END IF;
            ELSIF evidence ? 'inference_units' THEN RETURN false;
            ELSIF""" if local else "IF"
    return """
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
                    'operation_id','outcome','usage','proxy_attempt','proxy_connect_us','proxy_connect_failed','provider_retry_after'""" + fields + """
                ] <> '{}'::jsonb
                OR (evidence ? 'proxy_attempt' AND coalesce(evidence->>'proxy_attempt','') NOT IN ('not_sent','replacement'))
                OR (evidence ? 'proxy_connect_us' AND coalesce(evidence->>'proxy_connect_us','') !~ '^[0-9]{1,12}$')
                OR (evidence ? 'proxy_connect_failed' AND evidence->'proxy_connect_failed'<>'true'::jsonb)
                OR (evidence ? 'proxy_connect_failed' AND evidence ? 'proxy_connect_us')
                OR jsonb_typeof(evidence->'operation_id') <> 'string'
                OR coalesce(evidence->>'outcome','') NOT IN ('completed','rejected','unknown')
                OR (result='settled' AND (evidence->>'outcome'<>'completed'
                    OR (jsonb_typeof(evidence->'usage')<>'object'""" + tokens + """)))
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
            """ + units + """ op.tariff->>'source'='platform_free' THEN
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
                state=final_state, receipt=evidence, receipt_wire_digest=wire,""" + interruption + """
                usage_id=usage_ref, charged_rub=charge, held_rub=CASE WHEN final_state='reconciliation' THEN held_rub ELSE 0 END,
                pending_receipt=NULL, receipt_proof=NULL, receipt_retry_at=NULL, updated_at=clock_timestamp()
             WHERE operation_id=op.operation_id;
            RETURN true;
        END
        $$
    """


def _reserve(*, local: bool) -> str:
    # Preserve the 0087 writer on rollback. All priced endpoints share its
    # balance, monthly budget, project limit and single journal insert.
    free = """
            IF binding ? 'unit_tariff' AND method IN ('embeddings','rerank') AND NOT binding ? 'execution' THEN
                tariff_snapshot := binding->'unit_tariff';
                IF NOT managed OR p_digest IS NOT NULL OR tariff_snapshot->>'unit_rub' IS DISTINCT FROM '0'
                THEN RETURN 'denied'; END IF;
            ELSIF""" if local else "IF"
    priced = """
                IF binding ? 'unit_tariff' THEN
                    IF p_digest IS NOT NULL OR method NOT IN (
                        'embeddings','rerank','audio/transcriptions','audio/speech','audio/vad','audio/vad/stream'
                    ) THEN RETURN 'denied'; END IF;
                    tariff_snapshot := binding->'unit_tariff';
                    maximum := (tariff_snapshot->>'unit_rub')::numeric * (tariff_snapshot->>'units')::numeric;
                ELSIF""" if local else "IF"
    own = """
            IF NOT managed AND binding ? 'unit_tariff' THEN
                tariff_snapshot := binding->'unit_tariff';
                IF p_digest IS NOT NULL OR tariff_snapshot->>'unit_rub' IS DISTINCT FROM '0'
                    OR binding->>'cost_origin' IS DISTINCT FROM 'company'
                THEN RETURN 'denied'; END IF;
            END IF;""" if local else ""
    return """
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
            """ + free + """ free IS NOT NULL THEN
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
                """ + priced + """ binding->>'maximum_usd' <> 'None' THEN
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
            """ + own + """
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
            IF managed OR tariff_snapshot IS NOT NULL THEN
                RETURN jsonb_build_object('held', maximum::text, 'tariff', tariff_snapshot)::text;
            END IF;
            RETURN 'ok';
        END
        $$
    """


def _receipts(ctx: MigrationContext, *, units: bool) -> None:
    # Preserve the 0085 signature, privileges and lease during rolling upgrades.
    # A company-paid unit still needs its pinned quantity on replay.
    byok = "OR (o.cost_origin='company' AND o.tariff->>'source'='inference')" if units else ""
    ctx.execute(f"""
        CREATE OR REPLACE FUNCTION public.router_claim_batch(only_published boolean)
        RETURNS TABLE (operation_id text, body text, proof text, attempt bigint, last_attempt boolean,
                       method text, binding text, pricing text)
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            WITH due AS (
                SELECT o.operation_id FROM public.router_operations o
                 WHERE o.receipt_retry_at <= statement_timestamp() AND o.receipt IS NULL
                   AND o.state IN ('admitted', 'reconciliation')
                   AND (NOT only_published OR o.network_path->>'settlement_digest' IS NOT NULL)
                 ORDER BY o.receipt_retry_at, o.operation_id
                 LIMIT 8 FOR UPDATE SKIP LOCKED
            )
            UPDATE public.router_operations o
               SET receipt_attempts = o.receipt_attempts + 1,
                   receipt_retry_at = CASE WHEN o.receipt_attempts < 11 THEN
                       statement_timestamp() + make_interval(secs => 15 * (1 << least(o.receipt_attempts, 5)::int))
                   END
              FROM due WHERE o.operation_id = due.operation_id
            RETURNING o.operation_id::text, o.pending_receipt, o.receipt_proof, o.receipt_attempts,
                o.receipt_retry_at IS NULL, o.endpoint::text, o.network_path->>'settlement_digest',
                CASE WHEN ((o.cost_origin='platform' AND
                       (o.reservation_id=o.operation_id OR o.tariff->>'source'='platform_free')) {byok})
                     AND o.network_path->>'settlement_digest' IS NOT NULL
                     THEN jsonb_build_object('held',o.held_rub::text,'tariff',o.tariff)::text END
        $$
    """)
    # Only the read wrapper may obtain a platform account, catalog or
    # dimension probe. Its result cannot be replayed as a financial witness.
    query = "public.router_turn_context(p_release,request::jsonb,false)::text"
    if units:
        query = """
            CASE WHEN request::jsonb->>'service'='platform' THEN (
                SELECT jsonb_build_object('binding',entry,'project',p.project_id,
                                          'publication_id',p.publication_id)::text
                FROM public.router_turn_publications p
                CROSS JOIN LATERAL jsonb_array_elements(p.bindings->'services') entry
                WHERE p.release=p_release AND p.company_id='system' AND p.target_id=':units'
                  AND entry - 'execution'=request::jsonb->'selector'
                  AND p.stamp=public.router_catalog_dependencies(p.company_id,'{}')
            ) ELSE """ + query + " END"
    ctx.execute(f"""
        CREATE OR REPLACE FUNCTION public.router_turn_lookup(p_release text, request text)
        RETURNS text LANGUAGE sql VOLATILE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT {query}
        $$
    """)
    populated = "AND (p.target_id<>':units' OR p.bindings<>'{}'::jsonb)" if units else ""
    ctx.execute(f"""
        CREATE OR REPLACE FUNCTION public.router_turn_probe(p_release text) RETURNS text
        LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT p.readiness_proof FROM public.router_turn_publications p
             WHERE p.release = p_release {populated}
               AND p.stamp = public.router_catalog_dependencies(p.company_id, array_remove(ARRAY[p.model_id], NULL))
             LIMIT 1
        $$
    """)
