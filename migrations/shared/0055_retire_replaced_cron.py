"""Retire system cron entries replaced by Networkle and RAG. GC owns the orphaned Redis keys."""

from oxyde.migrations import MigrationContext

depends_on = "0054_router_model_selection"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("""
        UPDATE scheduler_tasks
        SET status = 'cancelled', schedule_id = NULL, next_run_at = NULL, updated_at = CURRENT_TIMESTAMP
        WHERE company_id = 'system' AND created_by_user_id IS NULL
          AND target_service = 'networkle' AND schedule_type = 'cron'
          AND status IN ('pending', 'paused')
          AND task_name IN ('crm_refresh_memory_banks', 'crm_reembed_stale_documents_tick',
                            'crm_reconcile_daily_summary')
    """)


def downgrade(ctx: MigrationContext) -> None:
    _ = ctx
    raise RuntimeError("Retired task names have no registered consumers.")
