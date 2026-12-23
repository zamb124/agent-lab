"""Flows task: LLM-описания tag-групп platform tools."""

from typing import Annotated

from taskiq import Context as TaskiqContext
from taskiq import TaskiqDepends

from apps.flows.di import Di
from apps.flows.src.tasks.task_names import TASK_TOOL_TAG_GROUPS_DESCRIBE_TICK
from core.context import reset_context, set_context
from core.identity.system_bootstrap import build_system_admin_job_context
from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.tasks import platform_task
from core.types import JsonObject

logger = get_logger(__name__)


@platform_task(TASK_TOOL_TAG_GROUPS_DESCRIBE_TICK)
async def tool_tag_groups_describe_tick(
    taskiq_context: Annotated[TaskiqContext, TaskiqDepends()],
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    system_task: str | None = None,
    *,
    di: Di,
) -> JsonObject:
    """Обновляет платформенные LLM-описания tag-групп tools."""
    if company_id is not None and company_id != SYSTEM_COMPANY_ID:
        raise ValueError("Tool catalog is a platform job")
    _ = system_task
    scheduler_context = await build_system_admin_job_context(
        trace_id=f"scheduler:tool_tag_groups_describe:{schedule_task_id}",
        session_id=f"tool_tag_groups_describe:{schedule_task_id}",
    )
    token = set_context(scheduler_context)
    try:
        stats = await di.tool_tag_group_service.describe_all_platform_tags(job_id=taskiq_context.message.task_id)
        logger.info(
            "tool_tag_groups.describe_tick_done",
            schedule_task_id=schedule_task_id,
            tags_total=stats.tags_total,
            tags_updated=stats.tags_updated,
            tags_skipped=stats.tags_skipped,
        )
        return stats.model_dump(mode="json")
    finally:
        reset_context(token)
