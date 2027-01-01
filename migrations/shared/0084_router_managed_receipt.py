"""Pay only from one published reservation. The ledger trigger owns the company projection."""

from oxyde.migrations import MigrationContext

depends_on = "0083_router_admission"

_FINISH = "public.router_finish_published(text,text,text,text)"
_LEDGER_TRIGGERS = ("billing_apply_transfer", "billing_guard_projection")


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    # The existing invoker triggers use unqualified ledger names. Pin those
    # lookups without expanding the SECURITY DEFINER function's search path.
    for trigger in _LEDGER_TRIGGERS:
        ctx.execute(f"ALTER FUNCTION public.{trigger}() SET search_path = pg_catalog, public, pg_temp")
    ctx.execute("""
        CREATE FUNCTION public.router_finish_published(body text, proof text, result text, amount text)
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
                   OR op.network_path->>'proxy' IS NOT NULL OR op.network_path->>'can_replace'='true'
                   OR evidence ?| ARRAY['proxy_attempt','proxy_connect_us','proxy_connect_failed']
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
    ctx.execute(f"REVOKE ALL ON FUNCTION {_FINISH} FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute(f"DROP FUNCTION {_FINISH}")
        for trigger in _LEDGER_TRIGGERS:
            ctx.execute(f"ALTER FUNCTION public.{trigger}() RESET search_path")
