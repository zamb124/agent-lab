"""Post Router usage from the locked operation. Permit direct BYOK settlement without a debit."""

from oxyde.migrations import MigrationContext

depends_on = "0080_router_replacement"

_USAGE = "public.router_add_usage(public.router_operations,text,text,jsonb,jsonb)"
_DIRECT = "public.router_finish_byok(text,text,text)"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    # Called with the locked record by Billing and by the narrowly scoped receipt command.
    # No EXECUTE grant for Router. Only the ledger owner can supply a charge or an independent decision.
    ctx.execute("""
        CREATE FUNCTION public.router_add_usage(
            op public.router_operations, amount_rub text, session_ref text, evidence jsonb, reconciliation jsonb
        ) RETURNS text LANGUAGE sql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
            INSERT INTO public.usage (
                usage_id, user_id, company_id, session_id, usage_type, resource_name, cost, quantity,
                metadata, span_id, rule_id, "timestamp"
            )
            SELECT gen_random_uuid()::text, op.user_id, op.company_id, session_ref,
                (CASE WHEN op.tariff->>'source' = 'inference' AND op.endpoint LIKE 'audio/%' THEN 'tool_call'
                      WHEN op.endpoint = 'embeddings' THEN 'embedding_request'
                      WHEN op.endpoint = 'rerank' THEN 'rerank_request'
                      ELSE 'llm_request' END)::public.usage_type_enum,
                CASE WHEN op.tariff->>'source' = 'inference' THEN op.tariff->>'resource' ELSE 'router:inference' END,
                amount_rub::numeric,
                CASE WHEN op.tariff->>'source' = 'inference' THEN (op.tariff->>'units')::bigint ELSE 1 END,
                jsonb_build_object(
                    'operation_id', op.operation_id, 'project_id', op.project_id, 'model', op.model_id,
                    'endpoint', op.endpoint, 'tariff', op.tariff, 'receipt', evidence, 'charge_rub', amount_rub,
                    'reconciliation', reconciliation, 'cost_origin', op.cost_origin
                ), op.operation_id, 'router:inference', clock_timestamp()
            FROM public.users u WHERE u.user_id = op.user_id
            RETURNING usage_id::text
        $$
    """)
    ctx.execute(f"REVOKE ALL ON FUNCTION {_USAGE} FROM PUBLIC")
    ctx.execute("""
        CREATE FUNCTION public.router_finish_byok(body text, proof text, result text)
        RETURNS boolean LANGUAGE plpgsql STRICT SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp SET lock_timeout = '350ms' AS $$
        DECLARE
            evidence jsonb;
            counters jsonb;
            op public.router_operations%ROWTYPE;
            owner_id text;
            wire_digest text;
            usage_ref text;
            expected_proof text;
        BEGIN
            IF octet_length(body) NOT BETWEEN 1 AND 8192 OR body IS NOT JSON OBJECT WITH UNIQUE KEYS
                OR proof !~ '^[a-f0-9]{64}$' THEN
                RETURN false;
            END IF;
            evidence := body::jsonb;
            IF NOT (evidence ?& ARRAY['operation_id', 'outcome', 'usage'])
               OR evidence - ARRAY['operation_id','outcome','usage'] <> '{}'::jsonb
               OR jsonb_typeof(evidence->'operation_id') <> 'string'
               OR NOT (CASE evidence->>'outcome'
                    WHEN 'completed' THEN result = 'settled' AND jsonb_typeof(evidence->'usage') = 'object'
                    WHEN 'rejected' THEN result = 'rejected' AND evidence->'usage' = 'null'::jsonb
                    WHEN 'unknown' THEN result = 'reconciliation'
                    ELSE false END) THEN
                RETURN false;
            END IF;
            -- Only typed Rust receipts reach this role. Never accept transport observations,
            -- a tariff or a platform charge through this command.
            evidence := jsonb_strip_nulls(evidence);
            counters := evidence->'usage';
            IF counters IS NOT NULL THEN
                IF jsonb_typeof(counters) <> 'object' OR counters - ARRAY[
                       'prompt_tokens','completion_tokens','total_tokens','search_units','cost',
                       'prompt_tokens_details','completion_tokens_details'
                   ] <> '{}'::jsonb OR NOT (counters ? 'prompt_tokens' OR counters - 'cost' = '{}'::jsonb AND counters ? 'cost')
                   OR (counters ? 'prompt_tokens' AND jsonb_typeof(counters->'prompt_tokens') <> 'number')
                   OR (counters ? 'cost' AND jsonb_typeof(counters->'cost') <> 'number') THEN
                    RETURN false;
                END IF;
                IF counters ? 'cost' THEN
                    -- Keep the decimal lexeme, including negative exponents, without a float conversion.
                    evidence := jsonb_set(evidence, '{usage,cost}', to_jsonb(body::json #>> '{usage,cost}'));
                END IF;
            END IF;
            expected_proof := encode(sha256(convert_to(proof, 'UTF8')), 'hex');
            SELECT r.company_id INTO owner_id FROM public.router_operations r
            WHERE r.operation_id = evidence->>'operation_id' AND r.network_path->>'settlement_digest' = expected_proof;
            IF NOT FOUND THEN RETURN false; END IF;
            -- Same order as Billing. A concurrent reconciliation may have won either lock.
            PERFORM 1 FROM public.companies c WHERE c.company_id = owner_id FOR UPDATE;
            IF NOT FOUND THEN RETURN false; END IF;
            SELECT r.* INTO op FROM public.router_operations r
             WHERE r.company_id = owner_id AND r.operation_id = evidence->>'operation_id'
               AND r.network_path->>'settlement_digest' = expected_proof
               AND r.cost_origin = 'company' AND r.tariff IS NULL AND r.held_rub = 0 AND r.reservation_id IS NULL
               AND NOT (jsonb_strip_nulls(r.network_path) ?| ARRAY[
                   'proxy','failed_proxy','alternate_proxy','replacement_grant'
               ]) AND r.network_path @> '{"can_replace":false, "failed_direct":false, "alternate_direct":false}'
             FOR UPDATE;
            IF NOT FOUND OR (counters IS NOT NULL AND NOT counters ? 'prompt_tokens'
                             AND op.endpoint NOT IN ('images/generations','images/edits')) THEN
                RETURN false;
            END IF;
            wire_digest := encode(sha256(convert_to(body, 'UTF8')), 'hex');
            IF op.receipt IS NOT NULL THEN
                RETURN op.receipt_wire_digest IS NOT DISTINCT FROM wire_digest AND op.state = result;
            END IF;
            IF NOT (op.state = 'admitted' OR (op.state = 'reconciliation' AND op.review_stage > 0))
               OR (op.pending_receipt IS NOT NULL AND op.pending_receipt <> body)
               OR op.usage_id IS NOT NULL OR op.charged_rub IS NOT NULL THEN
                RETURN false;
            END IF;
            IF result = 'settled' THEN
                usage_ref := public.router_add_usage(op, '0', NULL, evidence, NULL);
                IF usage_ref IS NULL THEN RETURN false; END IF;
            END IF;
            UPDATE public.router_operations SET
                state = result, receipt = evidence, receipt_wire_digest = wire_digest,
                usage_id = usage_ref, charged_rub = CASE WHEN usage_ref IS NOT NULL THEN 0 END,
                pending_receipt = NULL, receipt_proof = NULL, receipt_retry_at = NULL, updated_at = clock_timestamp()
             WHERE operation_id = op.operation_id;
            RETURN true;
        END
        $$
    """)
    ctx.execute(f"REVOKE ALL ON FUNCTION {_DIRECT} FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute(f"DROP FUNCTION {_DIRECT}")
        ctx.execute(f"DROP FUNCTION {_USAGE}")
