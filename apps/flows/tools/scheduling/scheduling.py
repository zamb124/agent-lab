"""
Tools для управления scheduled tasks.

Позволяют агентам создавать и управлять отложенными задачами.
Работают через ScheduleService.
"""

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.flows.src.models.scheduled_task import ContentType, ScheduledTaskInfo
from apps.flows.src.services.schedule_service import ScheduleService
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.sandbox_tool import SandboxTool
from core.types import JsonObject, require_json_object
from core.utils.time import InstantText, TimeZoneName, parse_instant


def _task_json(task: ScheduledTaskInfo) -> JsonObject:
    return require_json_object(task.model_dump(mode="json"), "scheduled_task")


class _ScheduledTaskContentArgs(BaseModel):
    """Общие поля для создания задачи с полезной нагрузкой message или tool_call."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    content_type: Literal["message", "tool_call"] = Field(
        ...,
        description='Тип: "message" — текст в сессию чата; "tool_call" — вызов тула по имени.',
    )
    content: str = Field(
        ...,
        min_length=1,
        description="При message — текст сообщения; при tool_call — имя тула (tool_id).",
    )
    tool_args: JsonObject | None = Field(
        None,
        description="Аргументы для tool_call (объект JSON); для message обычно не передаётся.",
    )
    description: str | None = Field(
        None,
        description="Краткое описание задачи для списка и логов планировщика.",
    )


class ScheduleCronArgs(_ScheduledTaskContentArgs):
    timezone: TimeZoneName = Field(..., min_length=1, description="Часовой пояс IANA, например Europe/Moscow. Уточни зону у пользователя, если она неизвестна.")
    cron: str = Field(
        ...,
        min_length=1,
        description="Cron из 5 полей, например '0 10 * * *' (ежедневно 10:00) или '*/5 * * * *' (каждые 5 минут).",
    )


class ScheduleIntervalArgs(_ScheduledTaskContentArgs):
    interval_minutes: int = Field(
        ...,
        ge=1,
        description="Период повтора в минутах.",
    )


class ScheduleOneTimeArgs(_ScheduledTaskContentArgs):
    run_at: InstantText = Field(
        ...,
        min_length=1,
        description="Момент запуска с часовым поясом, например 2026-01-15T10:00:00+03:00.",
    )


class CancelScheduledTaskArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    schedule_task_id: str = Field(
        ...,
        min_length=1,
        description="schedule_task_id задачи, как в ответе при создании или в list_scheduled_tasks.",
    )


class ListScheduledTasksArgs(BaseModel):
    """Список задач берётся из state.session_id; отдельных аргументов нет."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


@SandboxTool.declare(
    name="schedule_cron_task",
    description="Создает периодическую задачу по cron расписанию. Примеры cron: '0 10 * * *' (каждый день в 10:00), '*/5 * * * *' (каждые 5 минут), '0 9 * * 1' (каждый понедельник в 9:00)",
    tags=["scheduling"],
    parameters_model=ScheduleCronArgs,
    effects=["create"],
    confirmation_floor="preview",
)
async def schedule_cron_task(
    cron: str,
    timezone: str,
    content_type: str,
    content: str,
    tool_args: JsonObject | None = None,
    description: str | None = None,
    *,
    state: ExecutionState,
    schedule_service: ScheduleService,
) -> JsonObject:
    ct = ContentType(content_type)

    task = await schedule_service.schedule_cron_task(
        flow_id=state.session_flow_id,
        session_id=state.session_id,
        user_id=state.user_id,
        cron=cron,
        timezone=timezone,
        content_type=ct,
        content=content,
        tool_args=tool_args,
        description=description,
    )

    payload = _task_json(task)
    state.scheduled_tasks.append(payload)
    return payload


@SandboxTool.declare(
    name="schedule_interval_task",
    description="Создает периодическую задачу с интервалом в минутах",
    tags=["scheduling"],
    parameters_model=ScheduleIntervalArgs,
    effects=["create"],
    confirmation_floor="preview",
)
async def schedule_interval_task(
    interval_minutes: int,
    content_type: str,
    content: str,
    tool_args: JsonObject | None = None,
    description: str | None = None,
    *,
    state: ExecutionState,
    schedule_service: ScheduleService,
) -> JsonObject:
    ct = ContentType(content_type)

    task = await schedule_service.schedule_interval_task(
        flow_id=state.session_flow_id,
        session_id=state.session_id,
        user_id=state.user_id,
        interval_minutes=interval_minutes,
        content_type=ct,
        content=content,
        tool_args=tool_args,
        description=description,
    )

    payload = _task_json(task)
    state.scheduled_tasks.append(payload)
    return payload


@SandboxTool.declare(
    name="schedule_one_time_task",
    description="Создает одноразовую задачу на конкретное время. Формат времени: ISO 8601 (например '2025-01-15T10:00:00')",
    tags=["scheduling"],
    parameters_model=ScheduleOneTimeArgs,
    effects=["create"],
    confirmation_floor="preview",
)
async def schedule_one_time_task(
    run_at: str,
    content_type: str,
    content: str,
    tool_args: JsonObject | None = None,
    description: str | None = None,
    *,
    state: ExecutionState,
    schedule_service: ScheduleService,
) -> JsonObject:
    ct = ContentType(content_type)
    run_at_dt = parse_instant(run_at)

    task = await schedule_service.schedule_one_time_task(
        flow_id=state.session_flow_id,
        session_id=state.session_id,
        user_id=state.user_id,
        run_at=run_at_dt,
        content_type=ct,
        content=content,
        tool_args=tool_args,
        description=description,
    )

    payload = _task_json(task)
    state.scheduled_tasks.append(payload)
    return payload


@SandboxTool.declare(
    name="list_scheduled_tasks",
    description="Показывает список запланированных задач текущей сессии",
    tags=["scheduling"],
    parameters_model=ListScheduledTasksArgs,
    effects=["read"],
)
async def list_scheduled_tasks(
    *,
    state: ExecutionState,
    schedule_service: ScheduleService,
) -> JsonObject:
    tasks = await schedule_service.list_tasks(session_id=state.session_id)
    return {
        "items": [_task_json(task) for task in tasks],
    }


@SandboxTool.declare(
    name="cancel_scheduled_task",
    description="Отменяет запланированную задачу по её ID",
    tags=["scheduling"],
    parameters_model=CancelScheduledTaskArgs,
    effects=["delete"],
    confirmation_floor="preview",
)
async def cancel_scheduled_task(
    schedule_task_id: str,
    *,
    state: ExecutionState,
    schedule_service: ScheduleService,
) -> JsonObject:
    success = await schedule_service.cancel_task(schedule_task_id)
    if not success:
        raise ValueError(
            f"Failed to cancel task {schedule_task_id}. "
            + "It may already be completed or may not exist."
        )

    state.scheduled_tasks = [
        t for t in state.scheduled_tasks if t.get("schedule_task_id") != schedule_task_id
    ]
    return {
        "schedule_task_id": schedule_task_id,
        "cancelled": True,
    }
