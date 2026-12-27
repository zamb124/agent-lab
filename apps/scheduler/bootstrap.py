"""One reconciliation path for system cron and interval schedules."""

from collections.abc import Callable

from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.scheduler import SchedulerService
from core.scheduler.models import (
    PlatformScheduleCreateRequest,
    PlatformScheduledTask,
    PlatformScheduleFilter,
    PlatformScheduleType,
    ScheduledTaskStatus,
)
from core.tasks import get_task_spec
from core.types import JsonObject
from core.utils.time import utcnow

logger = get_logger(__name__)


async def ensure_cron_schedule(
    *,
    target_service: str = "flows",
    payload: JsonObject | None = None,
    pending_match: Callable[[PlatformScheduledTask], bool] | None = None,
    scheduler_service: SchedulerService,
    config_enabled: bool,
    task_name: str,
    cron: str,
    log_label: str,
    run_now_on_start: bool = False,
) -> None:
    if not config_enabled:
        logger.info("scheduler.disabled.config", log_label=log_label)
        return
    await _ensure_schedule(
        scheduler_service, log_label, run_now_on_start,
        PlatformScheduleCreateRequest(
            target_service=target_service, task_name=task_name, queue_name=get_task_spec(task_name).queue,
            schedule_type=PlatformScheduleType.CRON, cron=cron, payload=payload or {},
        ),
        pending_match=pending_match,
    )


async def ensure_interval_schedule(
    *,
    scheduler_service: SchedulerService,
    config_enabled: bool,
    task_name: str,
    interval_seconds: int,
    target_service: str = "flows",
    payload: JsonObject,
    log_label: str,
    run_now_on_start: bool = False,
) -> None:
    if not config_enabled:
        logger.info("scheduler.disabled.config", log_label=log_label)
        return
    await _ensure_schedule(
        scheduler_service, log_label, run_now_on_start,
        PlatformScheduleCreateRequest(
            target_service=target_service, task_name=task_name, queue_name=get_task_spec(task_name).queue,
            schedule_type=PlatformScheduleType.INTERVAL, interval_seconds=interval_seconds,
            run_at=utcnow(), payload=payload,
        ),
    )


async def _ensure_schedule(
    service: SchedulerService,
    log_label: str,
    run_now_on_start: bool,
    request: PlatformScheduleCreateRequest,
    *,
    pending_match: Callable[[PlatformScheduledTask], bool] | None = None,
) -> None:
    tasks = await service.list(
        company_id=SYSTEM_COMPANY_ID, filters=PlatformScheduleFilter(task_name=request.task_name, limit=200),
    )
    compatible = [
        task for task in tasks
        if task.schedule_type == request.schedule_type
        and task.interval_seconds == request.interval_seconds
        and (pending_match is None or pending_match(task))
    ]
    pending = next((t for t in compatible if t.status == ScheduledTaskStatus.PENDING), None)
    if pending is None:
        paused = next((t for t in compatible if t.status == ScheduledTaskStatus.PAUSED), None)
        if paused is not None:
            pending = await service.resume(company_id=SYSTEM_COMPANY_ID, schedule_task_id=paused.schedule_task_id)
            logger.info("scheduler.schedule.resumed", log_label=log_label, schedule_task_id=pending.schedule_task_id)
    if pending is None:
        task = await service.create(company_id=SYSTEM_COMPANY_ID, user_id=None, request=request)
        logger.info("scheduler.schedule.created", log_label=log_label, schedule_task_id=task.schedule_task_id)
    else:
        task = await _reconcile_schedule(service, pending, request, log_label)
    if run_now_on_start:
        _ = await service.run_now(company_id=SYSTEM_COMPANY_ID, schedule_task_id=task.schedule_task_id)
        logger.info("scheduler.schedule.kicked", log_label=log_label, schedule_task_id=task.schedule_task_id)


async def _reconcile_schedule(
    service: SchedulerService,
    task: PlatformScheduledTask,
    request: PlatformScheduleCreateRequest,
    log_label: str,
) -> PlatformScheduledTask:
    expected = SchedulerService.canonical_payload(
        request.payload, company_id=SYSTEM_COMPANY_ID, schedule_task_id=task.schedule_task_id,
    )
    snapshot = await service.get_redis_snapshot(
        company_id=SYSTEM_COMPANY_ID, schedule_task_id=task.schedule_task_id,
    )
    recreate = not (
        snapshot.exists_in_redis
        and snapshot.schedule_id == task.schedule_id
        and snapshot.task_name == request.task_name
        and snapshot.cron == request.cron
        and snapshot.interval_seconds == request.interval_seconds
        and snapshot.kwargs == expected
    )
    if task.cron == request.cron and task.payload == expected and not recreate:
        if request.schedule_type == PlatformScheduleType.CRON:
            return await SchedulerService.reconcile_cron_clock(task)
        return task

    logger.warning(
        "scheduler.schedule.reconciling", log_label=log_label,
        schedule_task_id=task.schedule_task_id, recreate_schedule=recreate,
    )
    if request.cron is not None:
        return await service.reconcile_cron(
            company_id=SYSTEM_COMPANY_ID, schedule_task_id=task.schedule_task_id,
            cron=request.cron, payload=request.payload, recreate_schedule=recreate,
        )
    return await service.reconcile_payload(
        company_id=SYSTEM_COMPANY_ID, schedule_task_id=task.schedule_task_id,
        payload=request.payload, recreate_schedule=recreate,
    )
