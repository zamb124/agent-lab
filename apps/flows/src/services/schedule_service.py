"""Сервис управления scheduled tasks через единый scheduler API."""

import datetime

from apps.flows.src.models.scheduled_task import ContentType, ScheduledTaskInfo
from apps.flows.src.models.scheduled_task_payload import FlowScheduledTaskPayload
from apps.flows.src.tasks.task_names import TASK_EXECUTE_SCHEDULED
from core.clients.scheduler_client import SchedulerClient
from core.clients.service_client import ServiceClientError
from core.logging import get_logger
from core.scheduler.models import (
    PlatformScheduleCreateRequest,
    PlatformScheduledTask,
    PlatformScheduleFilter,
    PlatformScheduleType,
    ScheduledTaskStatus,
)
from core.types import JsonObject, parse_json_object

logger = get_logger(__name__)


class ScheduleService:
    """Сервис scheduling для flows.

    Source of truth — платформенный scheduler control-plane
    (``core.scheduler.SchedulerService`` + таблица ``scheduler_tasks``
    в shared БД).
    """

    def __init__(self, scheduler_client: SchedulerClient) -> None:
        self._scheduler_client: SchedulerClient = scheduler_client

    def _map_task(self, task: PlatformScheduledTask) -> ScheduledTaskInfo:
        payload = FlowScheduledTaskPayload.model_validate(task.payload)
        schedule_type = PlatformScheduleType(task.schedule_type)

        return ScheduledTaskInfo(
            schedule_task_id=task.schedule_task_id,
            schedule_id=task.schedule_id,
            flow_id=payload.flow_id,
            session_id=payload.session_id,
            user_id=payload.user_id,
            schedule_type=schedule_type,
            content_type=payload.content_type,
            cron=task.cron,
            timezone=task.timezone,
            interval_minutes=int(task.interval_seconds / 60) if task.interval_seconds else None,
            run_at=task.run_at,
            content=payload.content,
            tool_args=payload.tool_args,
            description=payload.description,
            status=task.status,
            created_at=task.created_at,
            executed_at=task.last_run_at,
            next_run=task.next_run_at,
            error_message=task.error_message,
        )

    async def _create_scheduler_task(
        self,
        *,
        schedule_type: PlatformScheduleType,
        flow_id: str,
        session_id: str,
        user_id: str,
        content_type: ContentType,
        content: str,
        tool_args: JsonObject | None,
        description: str | None = None,
        cron: str | None = None,
        timezone: str = "UTC",
        interval_seconds: int | None = None,
        run_at: datetime.datetime | None = None,
    ) -> ScheduledTaskInfo:
        payload = FlowScheduledTaskPayload(
            flow_id=flow_id,
            session_id=session_id,
            user_id=user_id,
            content_type=content_type,
            content=content,
            tool_args=tool_args,
            description=description,
        )
        request = PlatformScheduleCreateRequest(
            target_service="flows",
            task_name=TASK_EXECUTE_SCHEDULED.name,
            queue_name=TASK_EXECUTE_SCHEDULED.queue,
            schedule_type=schedule_type,
            cron=cron,
            timezone=timezone,
            interval_seconds=interval_seconds,
            run_at=run_at,
            payload=parse_json_object(
                payload.model_dump_json(exclude_none=True),
                "FlowScheduledTaskPayload",
            ),
        )
        created = await self._scheduler_client.create_schedule(request)
        return self._map_task(created)

    async def schedule_cron_task(
        self,
        flow_id: str,
        session_id: str,
        user_id: str,
        cron: str,
        timezone: str,
        content_type: ContentType,
        content: str,
        tool_args: JsonObject | None = None,
        description: str | None = None,
    ) -> ScheduledTaskInfo:
        """
        Создает периодическую задачу по cron расписанию.

        Аргументы:
            flow_id: ID агента
            session_id: ID сессии
            user_id: ID пользователя
            cron: Cron выражение (например "0 10 * * *")
            timezone: Часовой пояс IANA для календарного времени запуска
            content_type: Тип контента (message/tool_call)
            content: Сообщение или имя tool
            tool_args: Аргументы для tool_call
            description: Описание задачи

        Возвращает:
            ScheduledTaskInfo
        """
        task = await self._create_scheduler_task(
            schedule_type=PlatformScheduleType.CRON,
            flow_id=flow_id,
            session_id=session_id,
            user_id=user_id,
            content_type=content_type,
            content=content,
            tool_args=tool_args,
            description=description,
            cron=cron,
            timezone=timezone,
        )
        logger.info(
            "flows.scheduled.cron.task.created.scheduler",
            schedule_task_id=task.schedule_task_id,
            cron=cron,
        )
        return task

    async def schedule_interval_task(
        self,
        flow_id: str,
        session_id: str,
        user_id: str,
        interval_minutes: int,
        content_type: ContentType,
        content: str,
        tool_args: JsonObject | None = None,
        description: str | None = None,
    ) -> ScheduledTaskInfo:
        """
        Создает периодическую задачу с интервалом.

        Аргументы:
            flow_id: ID агента
            session_id: ID сессии
            user_id: ID пользователя
            interval_minutes: Интервал в минутах
            content_type: Тип контента (message/tool_call)
            content: Сообщение или имя tool
            tool_args: Аргументы для tool_call
            description: Описание задачи

        Возвращает:
            ScheduledTaskInfo
        """
        task = await self._create_scheduler_task(
            schedule_type=PlatformScheduleType.INTERVAL,
            flow_id=flow_id,
            session_id=session_id,
            user_id=user_id,
            content_type=content_type,
            content=content,
            tool_args=tool_args,
            description=description,
            interval_seconds=interval_minutes * 60,
        )
        logger.info(
            "flows.scheduled.interval.task.created.scheduler",
            schedule_task_id=task.schedule_task_id,
            interval=interval_minutes,
        )
        return task

    async def schedule_one_time_task(
        self,
        flow_id: str,
        session_id: str,
        user_id: str,
        run_at: datetime.datetime,
        content_type: ContentType,
        content: str,
        tool_args: JsonObject | None = None,
        description: str | None = None,
    ) -> ScheduledTaskInfo:
        """
        Создает одноразовую задачу на конкретное время.

        Аргументы:
            flow_id: ID агента
            session_id: ID сессии
            user_id: ID пользователя
            run_at: Время запуска (datetime с timezone)
            content_type: Тип контента (message/tool_call)
            content: Сообщение или имя tool
            tool_args: Аргументы для tool_call
            description: Описание задачи

        Возвращает:
            ScheduledTaskInfo
        """
        task = await self._create_scheduler_task(
            schedule_type=PlatformScheduleType.ONE_TIME,
            flow_id=flow_id,
            session_id=session_id,
            user_id=user_id,
            content_type=content_type,
            content=content,
            tool_args=tool_args,
            description=description,
            run_at=run_at,
        )
        logger.info(
            "flows.scheduled.one.time.task.created",
            schedule_task_id=task.schedule_task_id,
            run_at=run_at,
        )
        return task

    async def list_tasks(
        self, session_id: str, status: ScheduledTaskStatus | None = None
    ) -> list[ScheduledTaskInfo]:
        """
        Получает список задач для сессии.

        Аргументы:
            session_id: ID сессии
            status: Фильтр по статусу

        Возвращает:
            Список ScheduledTaskInfo
        """
        filtered: list[ScheduledTaskInfo] = []
        offset = 0
        while True:
            page = await self._scheduler_client.list_schedules(
                PlatformScheduleFilter(
                    status=status,
                    target_service="flows",
                    task_name=TASK_EXECUTE_SCHEDULED.name,
                    limit=500,
                    offset=offset,
                )
            )
            for item in page.items:
                if item.payload.get("session_id") == session_id:
                    filtered.append(self._map_task(item))
            offset += len(page.items)
            if not page.items or offset >= page.total:
                return filtered

    async def cancel_task(self, schedule_task_id: str) -> bool:
        """Отсутствующая задача даёт False. Ошибки доступа и транспорта пробрасываются."""
        try:
            cancelled = await self._scheduler_client.cancel_schedule(schedule_task_id)
        except ServiceClientError as exc:
            if exc.status_code == 404:
                return False
            raise
        logger.info(
            "flows.task.cancelled.scheduler.api.schedule_task_id",
            schedule_task_id=cancelled.schedule_task_id,
        )
        return True
