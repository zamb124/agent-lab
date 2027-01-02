-- Shared migration owner. Pass an existing dedicated LOGIN using psql -v identity_role=...
\set ON_ERROR_STOP on
BEGIN;
GRANT USAGE ON SCHEMA public TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_identity(text) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_publication_probe(text) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_catalog(text,text,text,boolean,bigint) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_admission_context(text,text,text[],text) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_claim_replacement(text,text,text,text,text,bigint,text,text) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_admit_published(text,text,text,bigint,text) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_turn_probe(text) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_local_probe(text) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_turn_lookup(text,text) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_admit_turn(text,text,text) TO :"identity_role";
GRANT EXECUTE ON FUNCTION public.router_admit_units(text,text,text) TO :"identity_role";
COMMIT;
