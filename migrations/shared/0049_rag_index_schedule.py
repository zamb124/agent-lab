"""Одно системное расписание для подготовки векторных индексов."""

from oxyde.migrations import MigrationContext

depends_on = "0048_inference_model_identity"


def upgrade(ctx: MigrationContext) -> None:
    # Расписания без ссылки в scheduler_tasks очищает PlatformSchedulesGcService.
    ctx.execute("""
        UPDATE scheduler_tasks
        SET status = 'cancelled', schedule_id = NULL, next_run_at = NULL, updated_at = CURRENT_TIMESTAMP
        WHERE company_id = 'system' AND created_by_user_id IS NULL
          AND target_service = 'networkle' AND task_name = 'networkle_reembed_stale_documents_tick'
          AND schedule_type = 'cron' AND status IN ('pending', 'paused')
    """)


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Restoring a second global indexing schedule would duplicate Router calls.")
