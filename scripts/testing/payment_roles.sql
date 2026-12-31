-- Disposable synthetic cluster only. Exercise the actual financial triggers with
-- no table ownership, no administrative sessions and no direct balance updates.
BEGIN;
CREATE ROLE payment_projection NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE ROLE payment_poster NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE ROLE payment_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO payment_projection, payment_poster, payment_reader;
GRANT SELECT ON companies, payment_transactions, external_payment_claims, balance_entries, usage TO payment_projection;
GRANT UPDATE (balance,billing_period_start,current_month_spent,balance_version) ON companies TO payment_projection;
GRANT INSERT ON balance_entries TO payment_projection;
ALTER FUNCTION billing_apply_transfer() SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION billing_apply_transfer() OWNER TO payment_projection;
ALTER FUNCTION billing_apply_transfer() SECURITY DEFINER;
ALTER FUNCTION billing_open_company() SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION billing_open_company() OWNER TO payment_projection;
ALTER FUNCTION billing_open_company() SECURITY DEFINER;
REVOKE ALL ON FUNCTION billing_apply_transfer(), billing_open_company() FROM PUBLIC;
GRANT SELECT ON companies, usage, balance_entries, balance_postings, payment_transactions,
    external_payment_claims TO payment_poster;
GRANT INSERT ON balance_entries, payment_transactions, external_payment_claims TO payment_poster;
GRANT UPDATE (status, completed_at, external_payment_id, balance_applied, receipt_check_at,
              next_check_at, metadata, payment_url) ON payment_transactions TO payment_poster;
-- PostgreSQL requires UPDATE on at least one column even for SELECT ... FOR UPDATE.
GRANT UPDATE (updated_at) ON companies TO payment_poster;
GRANT SELECT, INSERT ON payment_notifications TO payment_poster;
GRANT UPDATE (issue, processed, next_attempt_at, work_item_id) ON payment_notifications TO payment_poster;
GRANT INSERT ON usage TO payment_poster;
GRANT SELECT ON balance_entries, balance_postings TO payment_reader;
COMMIT;
