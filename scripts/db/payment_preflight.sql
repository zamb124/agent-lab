-- Run against an isolated shared snapshot before 0066. Return only nonzero counts.
-- An empty result cannot establish correctness of the imported opening balances.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL extra_float_digits = 3;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '5min';
WITH issues AS (
    SELECT 'invalid_balance' AS issue FROM companies
    WHERE balance IS NULL OR current_month_spent IS NULL
       OR balance::text IN ('NaN','Infinity','-Infinity')
       OR current_month_spent::text IN ('NaN','Infinity','-Infinity')
    UNION ALL
    SELECT 'invalid_cost' FROM usage
    WHERE cost IS NULL OR cost::text IN ('NaN','Infinity','-Infinity')
    UNION ALL
    SELECT 'invalid_payment_amount' FROM payment_transactions
    WHERE amount IS NULL OR amount <= 0 OR amount::text IN ('NaN','Infinity','-Infinity')
       OR amount::text::numeric <> trunc(amount::text::numeric,2)
    UNION ALL
    SELECT 'missing_bank_claim' FROM payment_transactions p
    WHERE p.balance_applied AND p.payment_provider IN ('invoice','tinkoff')
      AND NOT EXISTS (
          SELECT 1 FROM external_payment_claims x
          WHERE x.claim_id=p.payment_provider::text || ':' || p.external_payment_id
            AND x.payment_provider=p.payment_provider AND x.transaction_id=p.transaction_id
            AND x.external_payment_id=p.external_payment_id AND length(trim(x.external_payment_id))>0
      )
    UNION ALL
    SELECT 'claim_without_matching_order' FROM external_payment_claims x
    WHERE NOT EXISTS (
        SELECT 1 FROM payment_transactions p
        WHERE p.transaction_id=x.transaction_id AND p.payment_provider=x.payment_provider
          AND p.external_payment_id=x.external_payment_id
          AND x.claim_id=p.payment_provider::text || ':' || p.external_payment_id
    )
    UNION ALL
    SELECT 'inconsistent_payment_state' FROM payment_transactions
    WHERE (balance_applied AND status NOT IN ('success','review','refunded'))
       OR (NOT balance_applied AND status='success')
)
SELECT issue, count(*) FROM issues GROUP BY issue ORDER BY issue;
COMMIT;
