-- psql -XqAt -v ON_ERROR_STOP=1 -f author-window.sql в тестовом Worktracker после 0006.
-- Один сеанс, один набор данных, один запрос страницы. Меняем только индекс автора.
BEGIN;
SET LOCAL statement_timeout = '480s';
CREATE TEMP TABLE sample (LIKE public.work_items INCLUDING ALL) ON COMMIT DROP;
DO $$
DECLARE idx name;
BEGIN
  FOR idx IN SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
    WHERE i.indrelid='pg_temp.sample'::regclass AND pg_get_indexdef(i.indexrelid) LIKE '%created_by%'
  LOOP
    EXECUTE format('DROP INDEX pg_temp.%I',idx);
  END LOOP;
END $$;
INSERT INTO pg_temp.sample
(work_item_id,company_id,title,created_by,created_at,updated_at,labels,assignment,hooks,links,variables,attachments)
SELECT 'wi_'||a||'_'||lpad(n::text,3,'0'), 'system','Оплата '||a,
       jsonb_build_object('actor_kind','user','user_id','u'||a),
       timestamp '2026-12-15'+((n-1)/4)*interval '1 second',timestamp '2026-12-16',
       '[]','{"assignee_kind":"unassigned"}','[]','[]','{}','[]'
FROM generate_series(1,1000) a CROSS JOIN generate_series(1,100) n;
ANALYZE pg_temp.sample;
CREATE TEMP TABLE elapsed (run int, version text, action text, sample_no int, ms numeric) ON COMMIT DROP;
DO $$
DECLARE
  v text;
  op text;
  base text := 'company_id=$1 AND created_by=$2::jsonb';
  query text;
  result jsonb;
  k int;
  actor jsonb;
  anchor text;
  card boolean;
  t int := 0;
BEGIN
  FOREACH v IN ARRAY ARRAY['0005','0006','0006','0005'] LOOP
    t := t+1;
    IF v='0005' THEN
      CREATE INDEX by_author ON pg_temp.sample USING gin(created_by);
    ELSE
      CREATE INDEX by_author ON pg_temp.sample(company_id,created_by,created_at,work_item_id);
    END IF;
    FOR i IN 1..128 LOOP
      k := (i-1)%8+1;
      actor := jsonb_build_object('actor_kind','user','user_id','u'||k);
      FOREACH op IN ARRAY ARRAY['first','second','card'] LOOP
        card := op='card';
        anchor := 'wi_'||k||CASE WHEN card THEN '_095' ELSE '_096' END;
        query := format($q$
          WITH matched AS MATERIALIZED (
             SELECT work_item_id,created_at FROM pg_temp.sample WHERE %s
          ), page AS (
             SELECT * FROM matched ORDER BY created_at DESC,work_item_id DESC LIMIT $4 OFFSET 0
          )
          SELECT tally.total,row_to_json(item) AS item FROM (SELECT count(*)::int AS total FROM matched) tally
          LEFT JOIN page ON true
          LEFT JOIN pg_temp.sample item ON item.work_item_id=page.work_item_id AND item.company_id=$1
          ORDER BY page.created_at DESC,page.work_item_id DESC
        $q$, base || CASE op
            WHEN 'first' THEN ''
            WHEN 'card' THEN ' AND work_item_id=$3'
            ELSE ' AND (created_at,work_item_id)<(SELECT created_at,work_item_id FROM pg_temp.sample WHERE '||base||' AND work_item_id=$3)'
            END);
        EXECUTE 'EXPLAIN (ANALYZE, TIMING OFF, FORMAT JSON) '||query INTO result
          USING 'system',actor,anchor,CASE WHEN card THEN 1 ELSE 5 END;
        IF (result->0->'Plan'->>'Actual Rows')::numeric IS DISTINCT FROM (CASE WHEN card THEN 1 ELSE 5 END) THEN
          RAISE EXCEPTION 'unexpected row count, run %, action %', t,op;
        END IF;
        IF i>8 THEN
          INSERT INTO pg_temp.elapsed VALUES(t,v,op,i-8,(result->0->>'Execution Time')::numeric);
        END IF;
      END LOOP;
    END LOOP;
    DROP INDEX pg_temp.by_author;
  END LOOP;
END $$;
SELECT json_build_object('run',run,'version',version,'action',action,'ms',array_agg(ms ORDER BY sample_no))
FROM pg_temp.elapsed GROUP BY run,version,action ORDER BY run,action;
ROLLBACK;
