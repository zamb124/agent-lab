"""
QueueAwareTaskiqScheduler и dispatch брокеров.

Перенесено из core/scheduler — содержит импорты apps/ брокеров через
``core.tasks.registry``, поэтому живёт в apps/, а не в core/.
"""

import uuid
from contextlib import AsyncExitStack
from typing import override

from taskiq import TaskiqScheduler
from taskiq.abc.schedule_source import ScheduleSource
from taskiq.exceptions import ScheduledTaskCancelledError
from taskiq.kicker import AsyncKicker
from taskiq.scheduler.scheduled_task import ScheduledTask
from taskiq.utils import maybe_awaitable
from taskiq_redis import RedisStreamBroker

from apps.scheduler.config import get_scheduler_settings
from core.db.oxyde_runtime import oxyde_databases
from core.logging import get_logger
from core.logging.attributes import EVENT_TASK_SCHEDULED
from core.scheduler import PlatformScheduledTask, ScheduledTaskStatus, SchedulerService
from core.scheduler.source import get_schedule_source
from core.tasks.registry import (
    get_task_spec,
    registered_queue_brokers,
    scheduled_task_specs,
)
from core.utils.time import utcnow

logger = get_logger(__name__)


def require_scheduled_tasks_registered() -> None:
    """Падение scheduler-процесса, если scheduled-задачи не на брокерах."""
    missing: list[str] = []
    brokers = registered_queue_brokers()
    for spec in scheduled_task_specs():
        broker = brokers.get(spec.queue)
        if broker is None or broker.find_task(spec.name) is None:
            missing.append(f"{spec.queue}:{spec.name}")
    if missing:
        raise RuntimeError(
            "TaskIQ scheduler: no scheduled tasks registered: "
            + ", ".join(sorted(missing))
        )
    logger.info(
        "task.scheduler_registration_ok",
        scheduled_count=len(scheduled_task_specs()),
        queues=sorted(brokers.keys()),
    )


class QueueAwareTaskiqScheduler(TaskiqScheduler):
    _resources: AsyncExitStack | None = None

    @override
    async def startup(self) -> None:
        shared = get_scheduler_settings().database.shared_url
        async with AsyncExitStack() as resources:
            _ = await resources.enter_async_context(oxyde_databases(default_url=shared, shared_url=shared))
            await super().startup()
            _ = resources.push_async_callback(super().shutdown)
            self._resources = resources.pop_all()
        logger.info("task.scheduler_ready")

    @override
    async def shutdown(self) -> None:
        if self._resources is not None:
            await self._resources.aclose()
            self._resources = None

    @staticmethod
    async def _binding(task: ScheduledTask) -> PlatformScheduledTask | None:
        company_id = task.kwargs.get("company_id")
        schedule_task_id = task.kwargs.get("schedule_task_id")
        if not isinstance(company_id, str) or not company_id or not isinstance(schedule_task_id, str) or not schedule_task_id:
            return None
        row = await PlatformScheduledTask.by_schedule_task_id(company_id, schedule_task_id)
        if (
            row is None or row.status != ScheduledTaskStatus.PENDING
            or row.schedule_id != task.schedule_id or row.task_name != task.task_name
        ):
            return None
        return row

    @override
    async def on_ready(self, source: ScheduleSource, task: ScheduledTask) -> None:
        """
        Kick через брокер очереди из TaskSpec (не stale Redis label).
        """
        try:
            queue_name = get_task_spec(task.task_name).queue
        except ValueError:
            # Redis может ещё содержать отменённое расписание до очередной сборки мусора.
            logger.error("task.schedule_not_registered", task_name=task.task_name, schedule_id=task.schedule_id)
            return
        task.labels["queue_name"] = queue_name
        brokers = registered_queue_brokers()
        target_broker = brokers.get(queue_name)
        if target_broker is None:
            raise ValueError(f"Unknown queue for scheduler dispatch: {queue_name}")
        try:
            await maybe_awaitable(source.pre_send(task))
        except ScheduledTaskCancelledError:
            logger.info(
                "task.scheduled_cancelled",
                task_name=task.task_name,
                schedule_id=task.schedule_id,
            )
        else:
            binding = await self._binding(task)
            if binding is None:
                logger.warning("task.stale_schedule", task_name=task.task_name, schedule_id=task.schedule_id)
                return
            trace_id = task.labels.get("trace_id") or f"sched:{uuid.uuid4().hex}"
            request_id = task.labels.get("request_id") or f"sched:{uuid.uuid4().hex}"
            service_name = task.labels.get("service_name") or "scheduler"
            task.labels["trace_id"] = trace_id
            task.labels["request_id"] = request_id
            task.labels["service_name"] = service_name
            task.labels["triggered_by"] = "scheduler"
            kicker: AsyncKicker[..., str] = AsyncKicker(
                task.task_name,
                target_broker,
                task.labels,
            )
            _ = await (
                kicker.with_labels(
                    schedule_id=task.schedule_id,
                    trace_id=trace_id,
                    request_id=request_id,
                    service_name=service_name,
                    triggered_by="scheduler",
                )
                .with_task_id(task_id=task.task_id)
                .kiq(*task.args, **task.kwargs)
            )
            sent_at = utcnow()
            await maybe_awaitable(source.post_send(task))
            await SchedulerService.record_scheduled_dispatch(binding, sent_at)
            logger.info(
                EVENT_TASK_SCHEDULED,
                task_name=task.task_name,
                queue=queue_name,
                schedule_id=task.schedule_id,
                trace_id=trace_id,
                request_id=request_id,
            )


def create_scheduler(redis_url: str) -> TaskiqScheduler:
    """Создаёт TaskiqScheduler с RedisScheduleSource."""
    source = get_schedule_source(redis_url)
    brokers = registered_queue_brokers()
    flows_broker = brokers.get("flows_worker")
    if not isinstance(flows_broker, RedisStreamBroker):
        raise RuntimeError(
            "create_scheduler: flows_worker broker is not registered (call wire_all)"
        )
    scheduler = QueueAwareTaskiqScheduler(broker=flows_broker, sources=[source])
    logger.info("task.scheduler_created")
    return scheduler


__all__ = ["create_scheduler", "require_scheduled_tasks_registered"]
