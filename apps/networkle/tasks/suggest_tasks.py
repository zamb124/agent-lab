from __future__ import annotations

import uuid

from apps.networkle.di import Di
from apps.networkle.models.task import NetworkleTask
from apps.networkle.tasks.networkle_context import set_networkle_context
from apps.networkle.tasks.task_names import NETWORKLE_GENERATE_NAMESPACE_SUGGESTS
from core.authz.errors import AuthzDenied
from core.authz.models import AuthzObject
from core.logging import get_logger
from core.models.identity_models import User, UserStatus
from core.scheduler.models import PlatformScheduledTask, ScheduledTaskStatus
from core.tasks import platform_task
from core.types import JsonObject
from core.utils.time import utcnow

logger = get_logger(__name__)


@platform_task(NETWORKLE_GENERATE_NAMESPACE_SUGGESTS)
async def networkle_generate_namespace_suggests_tick(
    company_id: str,
    namespace: str,
    schedule_task_id: str,
    *,
    di: Di,
) -> JsonObject:
    """Генерация саджестов (дубли/пропущенные) для namespace по крону."""
    schedule = await PlatformScheduledTask.by_schedule_task_id(company_id, schedule_task_id)
    if (
        schedule is None
        or schedule.status != ScheduledTaskStatus.PENDING
        or schedule.target_service != "networkle"
        or schedule.task_name != NETWORKLE_GENERATE_NAMESPACE_SUGGESTS.name
        or schedule.payload.get("namespace") != namespace
        or not schedule.created_by_user_id
    ):
        raise AuthzDenied("Active NetWorkle suggestion schedule required")
    actor = await User.get(schedule.created_by_user_id)
    if actor is None or actor.status != UserStatus.ACTIVE:
        raise AuthzDenied("Active schedule creator required")
    await di.authz_service.require_can_admin(AuthzObject.company(company_id), user_id=actor.user_id)
    logger.info(
        "networkle.suggests.generate.started",
        service="networkle_worker",
        company_id=company_id,
        namespace=namespace,
    )

    task_id = str(uuid.uuid4())
    now = utcnow()
    _ = await NetworkleTask.create(
        NetworkleTask(
            task_id=task_id,
            task_type="namespace_suggests_tick",
            status="running",
            stage="running",
            progress_pct=10,
            company_id=company_id,
            namespace=namespace,
            user_id=actor.user_id,
            payload={"schedule_task_id": schedule_task_id},
            started_at=now,
        )
    )

    try:
        await set_networkle_context(company_id=company_id, namespace=namespace, user_id=actor.user_id)
        summary = await di.suggest_service.generate_namespace_suggests(
            company_id=company_id,
            namespace=namespace,
        )
        summary_patch: JsonObject = {key: value for key, value in summary.items()}
        done = utcnow()
        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="completed",
            stage="completed",
            progress_pct=100,
            completed_at=done,
            payload_patch=summary_patch,
        )
        logger.info(
            "networkle.suggests.generate.finished",
            service="networkle_worker",
            company_id=company_id,
            namespace=namespace,
            **summary,
        )
        return summary_patch
    except Exception as exc:
        failed_at = utcnow()
        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="failed",
            stage="failed",
            progress_pct=100,
            error_message=str(exc),
            completed_at=failed_at,
        )
        raise
