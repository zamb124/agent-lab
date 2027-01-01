"""Flag overdue admissions without authorizing another delivery or changing money."""

from oxyde.migrations import MigrationContext

depends_on = "0069_router_free_windows"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.add_column(
        "router_operations",
        {
            "name": "review_stage",
            "column_type": {"kind": "big_integer"},
            "db_type": None,
            "nullable": False,
            "primary_key": False,
            "unique": False,
            "default": "0",
            "auto_increment": False,
            "max_length": None,
            "max_digits": None,
            "decimal_places": None,
        },
    )
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        CREATE INDEX router_review_due_idx ON router_operations (review_stage, created_at, operation_id)
        WHERE state IN ('admitted', 'reconciliation') AND review_stage < 2
    """)
    ctx.execute("""
        CREATE FUNCTION router_review_due(tenant text)
        RETURNS TABLE (operation_id text, company_id text, review_stage bigint, reason text)
        LANGUAGE sql VOLATILE SECURITY INVOKER SET search_path = pg_catalog, public AS $$
            -- Five minutes for the slowest finite operation, then 5 / 30 minutes of grace.
            -- Bound both index walks before ranking, including on the first run after downtime.
            WITH candidates AS MATERIALIZED (
                SELECT candidate.*
                FROM (VALUES (0, interval '10 minutes'), (1, interval '35 minutes')) AS t(stage, age)
                CROSS JOIN LATERAL (
                    SELECT o.operation_id, o.company_id, o.created_at, o.review_stage
                    FROM public.router_operations o
                    WHERE o.state IN ('admitted', 'reconciliation') AND o.review_stage < 2
                      AND o.review_stage = t.stage AND o.created_at <= statement_timestamp() - t.age
                      AND (tenant IS NULL OR o.company_id = tenant)
                    ORDER BY o.created_at, o.operation_id LIMIT 512
                ) candidate
            ), ranked AS (
                SELECT c.*, row_number() OVER (
                    PARTITION BY c.company_id ORDER BY c.created_at, c.operation_id
                ) AS position
                FROM candidates c
            ), claimed AS (
                SELECT o.operation_id
                FROM ranked c JOIN public.router_operations o ON o.operation_id = c.operation_id
                WHERE c.position <= 16 AND o.review_stage = c.review_stage
                  AND o.state IN ('admitted', 'reconciliation')
                ORDER BY c.created_at, c.operation_id
                LIMIT 128 FOR UPDATE OF o SKIP LOCKED
            )
            UPDATE public.router_operations o SET
                review_stage = CASE WHEN o.created_at <= statement_timestamp() - interval '35 minutes'
                                    THEN 2 ELSE 1 END,
                -- A live VAD session has no finite deadline. Signal its age separately.
                state = CASE WHEN o.endpoint = 'audio/vad/stream' AND o.receipt IS NULL
                             THEN o.state ELSE 'reconciliation' END
            FROM claimed x WHERE x.operation_id = o.operation_id
            RETURNING o.operation_id::text, o.company_id::text, o.review_stage,
                CASE WHEN o.state = 'admitted' THEN 'open_stream'
                     WHEN o.receipt IS NULL THEN 'missing_receipt'
                     WHEN o.receipt->>'outcome' = 'unknown' THEN 'unknown_outcome'
                     ELSE 'unconfirmed_cost' END
        $$
    """)


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
        ctx.execute("DROP FUNCTION router_review_due(text)")
        ctx.execute("DROP INDEX router_review_due_idx")
    ctx.drop_column("router_operations", "review_stage")
