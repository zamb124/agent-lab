-- psql -X -v ON_ERROR_STOP=1 -f author-query.sql в отдельном подключении к тестовому Worktracker.
BEGIN;
SET LOCAL statement_timeout = '40s';
CREATE TEMP TABLE work_items (LIKE public.work_items INCLUDING ALL) ON COMMIT DROP;
-- Повторяем исходную схему даже после миграций 0005 и 0006. Работаем только с копией.
DO $$
DECLARE idx name;
BEGIN
  FOR idx IN SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
  WHERE i.indrelid = 'pg_temp.work_items'::regclass
    AND pg_get_indexdef(i.indexrelid) LIKE '%created_by%'
  LOOP
    EXECUTE format('DROP INDEX pg_temp.%I', idx);
  END LOOP;
END $$;
INSERT INTO pg_temp.work_items
(work_item_id,company_id,title,created_by,created_at,updated_at,labels,assignment,hooks,links,variables,attachments)
SELECT 'wi_' || lpad(i::text,8,'0'), 'company_a','Повторная оплата '||i,
jsonb_build_object('actor_kind','user','user_id','owner_'||(i%1000)),
timestamp '2026-12-15' + (i / 20) * interval '1 second', timestamp '2026-12-16',
'[]','{"assignee_kind":"unassigned"}','[]','[]','{}','[]' FROM generate_series(1,100000) i;
ANALYZE pg_temp.work_items;
PREPARE batch AS SELECT row_to_json(work_items) AS item FROM pg_temp.work_items WHERE company_id=$1 AND created_by @> $2::jsonb ORDER BY created_at DESC, work_item_id DESC LIMIT 5;
PREPARE amount AS SELECT count(*)::int AS total FROM pg_temp.work_items WHERE company_id=$1 AND created_by @> $2::jsonb;
PREPARE subsequent AS SELECT row_to_json(work_items) AS item FROM pg_temp.work_items WHERE company_id=$1 AND created_by @> $2::jsonb AND (created_at,work_item_id)<(SELECT created_at,work_item_id FROM pg_temp.work_items WHERE company_id=$1 AND created_by @> $2::jsonb AND work_item_id=$3) ORDER BY created_at DESC, work_item_id DESC LIMIT 5;

-- Шесть прогонов на вариант. Исключить первый и взять медиану пяти следующих.
CREATE TEMP VIEW author_plans AS
SELECT statement FROM generate_series(1, 6) AS rounds(n)
CROSS JOIN (VALUES
($q$EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) EXECUTE batch('company_a','{"actor_kind":"user","user_id":"owner_37"}');$q$),
($q$EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) EXECUTE amount('company_a','{"actor_kind":"user","user_id":"owner_37"}');$q$),
($q$EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) EXECUTE subsequent('company_a','{"actor_kind":"user","user_id":"owner_37"}','wi_00095037');$q$)
) AS queries(statement)
ORDER BY rounds.n, statement;
SELECT statement FROM author_plans
\gexec

CREATE INDEX author_gin ON pg_temp.work_items USING gin(created_by);
ANALYZE pg_temp.work_items;
DISCARD PLANS;
SELECT statement FROM author_plans
\gexec
DEALLOCATE batch;
DEALLOCATE amount;
DEALLOCATE subsequent;
ROLLBACK;
