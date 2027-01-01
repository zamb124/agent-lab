"""Count committed Free admissions, including pre-migration traffic, on one database clock."""

from oxyde.migrations import MigrationContext

depends_on = "0068_company_grant_epochs"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.execute("""
        CREATE INDEX router_free_provider_window_idx
        ON router_operations ((tariff->>'provider'), created_at DESC)
        WHERE tariff->>'source' = 'platform_free'
    """)
    ctx.execute("""
        CREATE INDEX router_free_project_window_idx
        ON router_operations ((tariff->>'provider'), company_id, project_id, created_at DESC)
        WHERE tariff->>'source' = 'platform_free'
    """)
    ctx.execute("""
        CREATE OR REPLACE FUNCTION router_free_window(
            provider text, rpm bigint, daily bigint, project_rpm bigint,
            company text, project text
        ) RETURNS TABLE (observed_at timestamptz, retry_after integer)
        LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, public AS $$
        DECLARE
            minute_at timestamptz;
            day_at timestamptz;
            project_at timestamptz;
        BEGIN
            IF provider IS NULL OR provider = '' OR
               (company IS NULL) <> (project IS NULL) OR
               (num_nonnulls(rpm, daily, project_rpm) NOT IN (0, 3)) OR
               project_rpm < 1 OR rpm < project_rpm OR daily < rpm THEN
                RAISE EXCEPTION 'Invalid Free window';
            END IF;
            IF company IS NOT NULL THEN
                -- A waiting writer must obtain a fresh snapshot after taking the lock.
                IF current_setting('transaction_isolation') <> 'read committed' THEN
                    RAISE EXCEPTION 'Free admission requires READ COMMITTED';
                END IF;
                PERFORM pg_advisory_xact_lock(1280198193, hashtext(provider));
            END IF;
            observed_at := clock_timestamp();
            IF rpm IS NULL THEN
                -- Unlimited today, but this admission still counts if the policy changes.
                retry_after := 0;
                RETURN NEXT;
                RETURN;
            END IF;
            SELECT r.created_at INTO minute_at FROM public.router_operations r
             WHERE r.tariff->>'source' = 'platform_free' AND r.tariff->>'provider' = provider
               AND r.created_at > observed_at - interval '60 seconds'
             ORDER BY r.created_at DESC LIMIT 1 OFFSET (rpm - 1);
            SELECT r.created_at INTO day_at FROM public.router_operations r
             WHERE r.tariff->>'source' = 'platform_free' AND r.tariff->>'provider' = provider
               AND r.created_at > observed_at - interval '24 hours'
             ORDER BY r.created_at DESC LIMIT 1 OFFSET (daily - 1);
            IF company IS NOT NULL THEN
                SELECT r.created_at INTO project_at FROM public.router_operations r
                 WHERE r.tariff->>'source' = 'platform_free' AND r.tariff->>'provider' = provider
                   AND r.company_id = company AND r.project_id = project
                   AND r.created_at > observed_at - interval '60 seconds'
                 ORDER BY r.created_at DESC LIMIT 1 OFFSET (project_rpm - 1);
            END IF;
            -- Older admissions may have been stamped by a host ahead of the DB.
            retry_after := least(86400, ceil(extract(epoch FROM (greatest(
                observed_at, minute_at + interval '60 seconds',
                day_at + interval '24 hours', project_at + interval '60 seconds'
            ) - observed_at))))::integer;
            RETURN NEXT;
        END
        $$
    """)


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("DROP FUNCTION router_free_window(text,bigint,bigint,bigint,text,text)")
    ctx.execute("DROP INDEX router_free_project_window_idx")
    ctx.execute("DROP INDEX router_free_provider_window_idx")
