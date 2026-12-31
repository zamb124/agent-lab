-- Aggregate checks only. Absence of sessions or replication is NOT proof of safety.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '10s';
SET LOCAL lock_timeout = '1s';

WITH clients AS (
    SELECT r.oid, r.rolsuper, r.rolcreaterole, r.rolbypassrls, count(*) AS sessions
    FROM pg_stat_activity s JOIN pg_roles r ON r.oid=s.usesysid
    WHERE s.datname=current_database() AND s.backend_type='client backend' AND s.pid<>pg_backend_pid()
    GROUP BY r.oid,r.rolsuper,r.rolcreaterole,r.rolbypassrls
), grants AS (
    SELECT c.oid,c.sessions,c.rolsuper,c.rolcreaterole,c.rolbypassrls,
           bool_or(pg_has_role(c.oid,t.relowner,'MEMBER')) AS owns_history,
           bool_or(has_table_privilege(c.oid,t.oid,'TRUNCATE')) AS can_truncate,
           bool_or(has_table_privilege(c.oid,t.oid,'DELETE')) AS can_delete,
           bool_or(has_any_column_privilege(c.oid,t.oid,'UPDATE')) AS can_rewrite
    FROM clients c CROSS JOIN pg_class t
    WHERE t.oid IN ('public.balance_entries'::regclass,'public.external_payment_claims'::regclass)
    GROUP BY c.oid,c.sessions,c.rolsuper,c.rolcreaterole,c.rolbypassrls
)
SELECT count(*) AS roles, coalesce(sum(sessions),0) AS sessions,
       count(*) FILTER (WHERE rolsuper OR rolcreaterole OR rolbypassrls) AS administrative_roles,
       count(*) FILTER (WHERE owns_history OR can_truncate OR can_delete OR can_rewrite) AS history_risk_roles,
       count(*) FILTER (WHERE has_column_privilege(oid,'public.companies','balance','UPDATE')
                          OR has_column_privilege(oid,'public.companies','balance_version','UPDATE')
                          OR has_column_privilege(oid,'public.companies','current_month_spent','UPDATE')
                          OR has_column_privilege(oid,'public.companies','billing_period_start','UPDATE')) AS projection_writers
FROM grants;

SELECT current_setting('archive_mode') AS archive_mode, current_setting('synchronous_commit') AS local_commit_mode,
       count(*) FILTER (WHERE state='streaming') AS streaming,
       count(*) FILTER (WHERE state='streaming' AND sync_state IN ('sync','quorum')) AS synchronous,
       max(pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)) AS max_replay_gap_bytes
FROM pg_stat_replication;
SELECT last_archived_time, last_failed_time, failed_count FROM pg_stat_archiver;
SELECT count(*) FILTER (WHERE position=0) AS openings,
       count(*) FILTER (WHERE position>0) AS subsequent_entries,
       count(*) FILTER (WHERE delta<>0 AND (legs IS DISTINCT FROM 2 OR net<>0)) AS unbalanced
FROM balance_entries e
LEFT JOIN (SELECT entry_id,count(*) AS legs,sum(amount) AS net FROM balance_postings GROUP BY entry_id) p USING(entry_id);
ROLLBACK;
