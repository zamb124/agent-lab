-- Run in the shared database as the migration owner. Pass a dedicated, existing
-- LOGIN name using psql -v receipt_role=... . Never pass its password as an argument.
\set ON_ERROR_STOP on
BEGIN;
GRANT USAGE ON SCHEMA public TO :"receipt_role";
GRANT EXECUTE ON FUNCTION public.router_finish_published(text,text,text,text), public.router_claim_batch(boolean),
    public.router_review_pending(),
    public.router_finish_byok(text, text, text), public.router_defer_receipt(text, text, integer),
    public.router_pending_byok(text, text), public.router_claim_receipts(), public.router_pause_receipt(text, bigint, integer)
    TO :"receipt_role";
COMMIT;
