-- psql -X -v ON_ERROR_STOP=1 -f author-plan.sql в отдельном подключении к тестовому Worktracker.
BEGIN;
SET LOCAL statement_timeout = '40s';
CREATE TEMP TABLE work_items (LIKE public.work_items INCLUDING ALL) ON COMMIT DROP;
PREPARE populate(text, integer) AS
INSERT INTO pg_temp.work_items
(work_item_id,company_id,title,created_by,created_at,updated_at,labels,assignment,hooks,links,variables,attachments)
SELECT $1 || lpad(i::text,8,'0'), 'system','Повторная оплата '||i,
jsonb_build_object('actor_kind','user','user_id','owner_'||(i%1000)),
timestamp '2026-12-15' + (i / 20) * interval '1 second', timestamp '2026-12-16',
'[]','{"assignee_kind":"unassigned"}','[]','[]','{}','[]' FROM generate_series(1,$2) i;

EXECUTE populate('tmp_', 30);
ANALYZE pg_temp.work_items;
PREPARE selected AS WITH matched AS MATERIALIZED (
 SELECT work_item_id,created_at FROM pg_temp.work_items WHERE company_id=$1 AND work_item_id=$2 AND created_by = $3::jsonb
 ), page AS (SELECT * FROM matched ORDER BY created_at DESC,work_item_id DESC LIMIT $4 OFFSET $5)
 SELECT tally.total,row_to_json(item) AS item FROM (SELECT count(*)::int AS total FROM matched) tally
 LEFT JOIN page ON true LEFT JOIN pg_temp.work_items item ON item.work_item_id=page.work_item_id AND item.company_id=$1
 ORDER BY page.created_at DESC,page.work_item_id DESC;
-- Изолируем повторное использование плана на небольшой таблице. Настройка локальна для транзакции.
SET LOCAL plan_cache_mode=force_generic_plan;
EXPLAIN(ANALYZE,BUFFERS,COSTS OFF) EXECUTE selected('system','wi_00095037','{"actor_kind":"user","user_id":"owner_37"}',1,0);
EXECUTE populate('wi_', 100000);
EXPLAIN(ANALYZE,BUFFERS,COSTS OFF) EXECUTE selected('system','wi_00095037','{"actor_kind":"user","user_id":"owner_37"}',1,0);
ANALYZE pg_temp.work_items;
EXPLAIN(ANALYZE,BUFFERS,COSTS OFF) EXECUTE selected('system','wi_00095037','{"actor_kind":"user","user_id":"owner_37"}',1,0);
DEALLOCATE selected;
DEALLOCATE populate;
ROLLBACK;
