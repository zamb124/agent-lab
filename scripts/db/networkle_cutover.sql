-- Offline upgrade of an existing standard platform cluster. Run from postgres
-- with psql -X -v previous_service=<previous service id> -f ... before bootstrap.
-- Each database is transactional. Re-running resumes after a completed step.
\set ON_ERROR_STOP on
SELECT :'previous_service' ~ '^[a-z][a-z0-9_]{1,28}$' AND :'previous_service' <> 'networkle'
    AND (SELECT count(*) FROM pg_database WHERE datname IN ('platform_' || :'previous_service','platform_networkle')) = 1 AS valid
\gset
\if :valid
\else
  DO $$ BEGIN RAISE EXCEPTION 'Expected exactly one source or destination database'; END $$;
\endif
-- Prove the source is the graph service before any non-transactional rename.
SELECT datname AS source_db, (datname <> 'platform_networkle') AS rename_needed
FROM pg_database WHERE datname IN ('platform_' || :'previous_service','platform_networkle')
\gset
\connect :source_db
SELECT EXISTS (
    SELECT FROM information_schema.columns WHERE table_schema='public' AND table_name='namespace_templates'
    AND column_name IN (:'previous_service' || '_settings', 'networkle_settings')
) AND to_regclass('public.relationships') IS NOT NULL
  AND to_regclass('public.entity_types') IS NOT NULL
  AND (SELECT count(*) FROM pg_tables WHERE schemaname='public'
       AND tablename IN (:'previous_service' || '_entities', 'networkle_entities',
                         :'previous_service' || '_suggests', 'networkle_suggests',
                         :'previous_service' || '_tasks', 'networkle_tasks')) = 3 AS graph_schema
\gset
\if :graph_schema
\else
  DO $$ BEGIN RAISE EXCEPTION 'Source is not a supported NetWorkle schema'; END $$;
\endif
\connect postgres
\if :rename_needed
SELECT format('ALTER DATABASE %I RENAME TO platform_networkle', datname)
FROM pg_database WHERE datname = 'platform_' || :'previous_service'
\gexec
\endif
\connect platform_networkle
BEGIN;
SET LOCAL lock_timeout = '5s';
SELECT set_config('cutover.previous', :'previous_service', true);
DO $$
DECLARE
    src text := current_setting('cutover.previous');
    part text;
    obj record;
    body text;
BEGIN
    FOREACH part IN ARRAY ARRAY['_entities', '_tasks', '_suggests'] LOOP
        IF to_regclass('public.' || src || part) IS NOT NULL THEN
            EXECUTE format('ALTER TABLE public.%I RENAME TO %I', src || part, 'networkle' || part);
        END IF;
        IF to_regclass('public.networkle' || part) IS NULL THEN RAISE EXCEPTION 'Missing table %', part; END IF;
    END LOOP;
    FOR obj IN SELECT indexname FROM pg_indexes
        WHERE schemaname = 'public' AND tablename IN ('networkle_entities','networkle_tasks','networkle_suggests')
        AND (starts_with(indexname, src || '_') OR indexname = 'ix_' || src || '_entities_fts')
    LOOP
        EXECUTE format('ALTER INDEX public.%I RENAME TO %I', obj.indexname, replace(obj.indexname, src || '_', 'networkle_'));
    END LOOP;
    IF EXISTS (SELECT FROM pg_trigger WHERE tgrelid='public.networkle_entities'::regclass
               AND tgname = 'trg_' || src || '_entities_search_vector') THEN
        EXECUTE format('ALTER TRIGGER %I ON public.networkle_entities RENAME TO trg_networkle_entities_search_vector',
                       'trg_' || src || '_entities_search_vector');
    END IF;
    FOR obj IN SELECT oid, proname, pg_get_function_identity_arguments(oid) AS args FROM pg_proc
        WHERE pronamespace = 'public'::regnamespace AND proname IN
        (src || '_require_mutable_bank',src || '_protect_memory_graph',src || '_entities_search_vector_update')
    LOOP
        EXECUTE format('ALTER FUNCTION public.%I(%s) RENAME TO %I', obj.proname, obj.args,
                       replace(obj.proname,src || '_','networkle_'));
        IF obj.proname = src || '_protect_memory_graph' THEN
            body := pg_get_functiondef(obj.oid);
            EXECUTE replace(replace(body,src || '_entities','networkle_entities'),
                            src || '_require_mutable_bank','networkle_require_mutable_bank');
        END IF;
    END LOOP;
END $$;
SELECT format('ALTER TABLE public.namespace_templates RENAME COLUMN %I TO networkle_settings',column_name)
FROM information_schema.columns WHERE table_schema='public' AND table_name='namespace_templates'
    AND column_name=:'previous_service' || '_settings'
\gexec
COMMIT;
\connect platform_shared
BEGIN;
SET LOCAL lock_timeout = '5s';
SELECT format('ALTER TABLE public.namespaces RENAME COLUMN %I TO networkle_settings',column_name)
FROM information_schema.columns WHERE table_schema='public' AND table_name='namespaces'
    AND column_name=:'previous_service' || '_settings'
\gexec
SELECT format('ALTER TYPE public.calendar_event_source_enum RENAME VALUE %L TO %L',enumlabel,'networkle')
FROM pg_enum WHERE enumtypid='public.calendar_event_source_enum'::regtype AND enumlabel=:'previous_service'
\gexec
UPDATE public.integration_credentials SET service='networkle' WHERE service=:'previous_service';
UPDATE public.api_keys SET scopes = (
    SELECT jsonb_agg(CASE val WHEN :'previous_service' || ':read' THEN 'networkle:read'
                              WHEN :'previous_service' || ':write' THEN 'networkle:write'
                              ELSE val END ORDER BY ord)
    FROM jsonb_array_elements_text(scopes) WITH ORDINALITY AS elements(val,ord)
) WHERE scopes ?| ARRAY[:'previous_service' || ':read', :'previous_service' || ':write'];
UPDATE public.scheduler_tasks SET target_service='networkle',
    task_name=replace(task_name, :'previous_service' || '.', 'networkle.'),
    queue_name=CASE WHEN queue_name=:'previous_service' OR starts_with(queue_name, :'previous_service' || '_')
                    THEN 'networkle' || substr(queue_name, length(:'previous_service') + 1) ELSE queue_name END
WHERE target_service=:'previous_service';
COMMIT;
\connect platform_wiki
BEGIN;
SELECT format('ALTER TYPE public.wiki_link_target_kind_enum RENAME VALUE %L TO %L', enumlabel,'networkle_entity')
FROM pg_enum WHERE enumtypid='public.wiki_link_target_kind_enum'::regtype AND enumlabel=:'previous_service' || '_entity'
\gexec
COMMIT;
\connect platform_worktracker
BEGIN;
SELECT format('ALTER TYPE public.work_item_kind_enum RENAME VALUE %L TO %L',enumlabel,'networkle_activity')
FROM pg_enum WHERE enumtypid='public.work_item_kind_enum'::regtype AND enumlabel=:'previous_service' || '_activity'
\gexec
COMMIT;
