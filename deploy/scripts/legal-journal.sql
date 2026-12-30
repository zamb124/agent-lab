-- Run via psql -XqAt. Supply either -v checkpoint=1 or -v reference=<trusted SHA-256>.
-- One snapshot, no personal data leaves PostgreSQL. Quiesce writes before taking the matching backup.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL timezone = 'UTC';

-- The journal must be protected on the restored database too. Include the trigger body in the reference.
SELECT encode(sha256(convert_to(proc.prosrc, 'UTF8')), 'hex') AS guard_hash
FROM pg_trigger AS trigger
JOIN pg_proc AS proc ON proc.oid = trigger.tgfoid
WHERE trigger.tgrelid = 'public.legal_records'::regclass
  AND trigger.tgname = 'legal_records_no_rewrite'
  AND trigger.tgenabled IN ('O', 'A')
  AND trigger.tgtype = 58  -- BEFORE DELETE, UPDATE, TRUNCATE FOR EACH STATEMENT
  AND trigger.tgqual IS NULL
  AND proc.oid = 'public.legal_records_guard()'::regprocedure
\gset

-- Bound string_agg memory even with millions of events. A digest covers the exact UTF-8 envelope.
WITH source AS (
    SELECT r.*, r.body::jsonb AS envelope,
           (row_number() OVER (ORDER BY r.record_id COLLATE "C") - 1) / 1024 AS batch
    FROM public.legal_records r
), chunks AS (
    SELECT batch, count(*) AS records,
           count(*) FILTER (WHERE purpose IN ('accepted', 'joined', 'order')) AS receipts,
           bool_and((
               digest = encode(sha256(convert_to(body, 'UTF8')), 'hex')
               AND record_id = envelope->>'id'
               AND actor_id = envelope->>'actor'
               AND host = envelope->>'host'
               AND purpose = envelope->>'purpose'
               AND subject_id = envelope->>'subject'
               AND recorded_at = (envelope->>'recorded_at')::timestamptz
               AND jsonb_typeof(envelope->'data') = 'object'
           ) IS TRUE) AS valid,
           encode(sha256(convert_to(string_agg(digest, '' ORDER BY record_id COLLATE "C"), 'UTF8')), 'hex') AS chunk_hash
    FROM source
    GROUP BY batch
)
SELECT sum(records) AS record_count, sum(receipts) AS receipt_count,
       encode(sha256(convert_to(:'guard_hash' || string_agg(chunk_hash, '' ORDER BY batch), 'UTF8')), 'hex') AS fingerprint
FROM chunks
HAVING bool_and(valid) AND sum(receipts) > 0
\gset

\if :{?reference}
    SELECT :'reference' = :'fingerprint' AS matched \gset
    \if :matched
        \echo MATCH records=:record_count receipts=:receipt_count sha256=:fingerprint
    \else
        DO $$ BEGIN RAISE EXCEPTION 'Restored journal differs from the trusted checkpoint'; END $$;
    \endif
\elif :{?checkpoint}
    \echo CHECKPOINT records=:record_count receipts=:receipt_count sha256=:fingerprint
\else
    DO $$ BEGIN RAISE EXCEPTION 'Provide reference or explicitly request a checkpoint'; END $$;
\endif
COMMIT;
