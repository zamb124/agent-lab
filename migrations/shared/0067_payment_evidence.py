"""Protect settled orders and consumed provider IDs notwithstanding company deletion."""

from oxyde.migrations import MigrationContext

depends_on = "0066_balance_entries"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("""
        CREATE TRIGGER claim_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON external_payment_claims
        FOR EACH STATEMENT EXECUTE FUNCTION billing_reject_rewrite()
    """)
    ctx.execute("""
        CREATE FUNCTION billing_keep_settled_order() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.balance_applied OR EXISTS (
                SELECT 1 FROM external_payment_claims WHERE transaction_id=OLD.transaction_id
            ) THEN
                IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Cannot remove a settled payment'; END IF;
                -- A refund can reserve the bank ID before the first capture.
                -- The initial bind may fill an empty ID, but cannot reassign it.
                IF (OLD.transaction_id,OLD.company_id,OLD.user_id,OLD.payment_provider,OLD.amount,
                    OLD.metadata->>'provider',OLD.created_at)
                   IS DISTINCT FROM
                   (NEW.transaction_id,NEW.company_id,NEW.user_id,NEW.payment_provider,NEW.amount,
                    NEW.metadata->>'provider',NEW.created_at)
                   OR (OLD.balance_applied AND NOT NEW.balance_applied)
                   OR ((OLD.balance_applied OR OLD.external_payment_id IS NOT NULL)
                       AND OLD.external_payment_id IS DISTINCT FROM NEW.external_payment_id)
                THEN RAISE EXCEPTION 'Cannot change a settled payment'; END IF;
                IF (OLD.balance_applied AND NEW.status NOT IN ('success','review','refunded'))
                    OR (OLD.status='refunded' AND NEW.status<>'refunded')
                THEN RAISE EXCEPTION 'Invalid state for a settled payment'; END IF;
            END IF;
            IF TG_OP='DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END $$
    """)
    ctx.execute("""
        CREATE TRIGGER settled_order_guard BEFORE UPDATE OR DELETE ON payment_transactions
        FOR EACH ROW EXECUTE FUNCTION billing_keep_settled_order()
    """)
    ctx.execute("""
        CREATE TRIGGER orders_no_truncate BEFORE TRUNCATE ON payment_transactions
        FOR EACH STATEMENT EXECUTE FUNCTION billing_reject_rewrite()
    """)
    # Claims are made before the order changes. Validate the final state at transaction commit.
    ctx.execute("""
        CREATE FUNCTION billing_verify_credit() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE effect text;
        BEGIN
            IF NOT NEW.balance_applied THEN RETURN NEW; END IF;
            IF TG_OP='INSERT' OR NOT OLD.balance_applied THEN
                effect := NEW.payment_provider::text;
            ELSIF NEW.status='refunded' AND OLD.status<>'refunded' THEN
                effect := 'refund';
            ELSE RETURN NEW;
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM balance_entries WHERE company_id=NEW.company_id AND kind=effect
                AND reference=NEW.transaction_id AND delta=CASE WHEN effect='refund' THEN -NEW.amount ELSE NEW.amount END
            ) THEN RAISE EXCEPTION 'Missing payment ledger entry'; END IF;
            IF NEW.payment_provider IN ('invoice','tinkoff') AND NOT EXISTS (
                SELECT 1 FROM external_payment_claims
                WHERE claim_id=NEW.payment_provider::text||':'||NEW.external_payment_id
                  AND transaction_id=NEW.transaction_id AND external_payment_id=NEW.external_payment_id
            ) THEN RAISE EXCEPTION 'Missing external payment claim'; END IF;
            RETURN NEW;
        END $$
    """)
    ctx.execute("""
        CREATE CONSTRAINT TRIGGER billing_verify_credit AFTER INSERT OR UPDATE OF balance_applied,status
        ON payment_transactions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
        WHEN (NEW.balance_applied) EXECUTE FUNCTION billing_verify_credit()
    """)


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("DROP TRIGGER billing_verify_credit ON payment_transactions")
    ctx.execute("DROP FUNCTION billing_verify_credit()")
    ctx.execute("DROP TRIGGER orders_no_truncate ON payment_transactions")
    ctx.execute("DROP TRIGGER settled_order_guard ON payment_transactions")
    ctx.execute("DROP FUNCTION billing_keep_settled_order()")
    ctx.execute("DROP TRIGGER claim_immutable ON external_payment_claims")
