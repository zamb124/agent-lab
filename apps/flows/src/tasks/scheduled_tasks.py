"""
Задачи для выполнения scheduled tasks.
"""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from apps.flows.config import get_settings
from apps.flows.di import Di
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.scheduled_task import ContentType
from apps.flows.src.services.execution_identity import resolve_execution_context
from apps.flows.src.state import ExecutionState
from apps.flows.src.tasks.task_names import TASK_EXECUTE_SCHEDULED
from apps.flows.src.tools.base import ToolArguments
from core.a2a import task_to_json_dict
from core.context import reset_context, set_context
from core.context.job_context import build_job_context
from core.identity.flow_employee import (
    flow_employee_curator_user_ids,
    is_flow_employee,
    is_flow_employee_user_id,
)
from core.logging import get_logger
from core.models.identity_models import Company, User
from core.push.presentation import PushPresentation
from core.scheduler import get_schedule_source
from core.scheduler.models import (
    PlatformScheduledTask,
    PlatformScheduleType,
    ScheduledTaskStatus,
)
from core.tasks import platform_task
from core.types import JsonObject, require_json_value
from core.utils.time import utcnow
from core.websocket.publisher import Notification, NotificationType, notify_user

logger = get_logger(__name__)


async def _resolve_escalation_targets(user_id: str) -> list[str]:
    """Кому слать эскалацию/уведомление о завершении.

    Обычный пользователь — самому себе. Если таргет — flow-сотрудник (фоновый
    запуск без человека-инициатора), эскалация уходит его кураторам.
    """
    if not is_flow_employee_user_id(user_id):
        return [user_id]
    employee = await User.get(user_id)
    if employee is None or not is_flow_employee(employee):
        return [user_id]
    curators = flow_employee_curator_user_ids(employee)
    return curators if curators else [user_id]


@platform_task(TASK_EXECUTE_SCHEDULED)
async def execute_scheduled_task(
    schedule_task_id: str,
    flow_id: str,
    session_id: str,
    user_id: str,
    content_type: str,
    content: str,
    tool_args: ToolArguments | None = None,
    description: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> JsonObject:
    """
    Выполняет scheduled task.

    Вызывается TaskIQ scheduler когда наступает время выполнения.

    При ошибке:
    - Помечает задачу как FAILED
    - Удаляет schedule из Redis (чтобы не повторялась)

    Аргументы:
        schedule_task_id: ID записи платформенного scheduler
        flow_id: ID flow
        session_id: ID сессии
        user_id: ID пользователя
        content_type: Тип ("message" или "tool_call")
        content: Сообщение или имя tool
        tool_args: Аргументы для tool_call
        description: Описание задачи

    Возвращает:
        Результат выполнения
    """
    logger.info(
        "flows.executing.scheduled.task.schedule_task_id.content_type",
        schedule_task_id=schedule_task_id,
        content_type=content_type,
        description=description,
    )
    task_content_type = ContentType(content_type)

    if not flow_id:
        raise ValueError("flow_id is required for scheduled task")
    if company_id is None:
        raise ValueError("company_id is required for scheduled task")

    company = await Company.get(company_id)
    if company is None:
        raise ValueError(f"scheduled task: company {company_id} not found")
    initiator_user = await User.get(user_id)
    if initiator_user is None:
        raise ValueError(f"scheduled task: user {user_id} not found")
    initiator_context = build_job_context(
        company=company,
        user=initiator_user,
        host="",
        trace_id="",
        session_id=session_id,
        channel="scheduler",
    )
    initiator_context.flow_id = flow_id

    session_flow_id, _, context_id = session_id.partition(":")
    if session_flow_id != flow_id or not context_id:
        raise ValueError("Scheduled session_id must match flow_id:context_id")
    token = set_context(initiator_context)
    try:
        if task_content_type == ContentType.MESSAGE:
            # Эта задача уже держит session lock. Завершение фиксирует process_flow_task.
            try:
                task = await di.flow_ingress_service.start_text(
                    flow_id=flow_id,
                    context=initiator_context,
                    content=content,
                    context_id=context_id,
                    metadata={"scheduled": True},
                    schedule_task_id=schedule_task_id,
                )
            except Exception as exc:
                await _fail_schedule(company_id, schedule_task_id, exc)
                raise
            return task_to_json_dict(task)

        async with schedule_run(company_id, schedule_task_id):
            if task_content_type != ContentType.TOOL_CALL or tool_args is None:
                raise ValueError("tool_args is required for scheduled tool_call")
            flow_config = await FlowConfig.current_for_flow(flow_id)
            if flow_config is None:
                raise ValueError(f"scheduled task: flow {flow_id} not found")
            execution = await resolve_execution_context(
                flow_config=flow_config,
                initiator_context=initiator_context,
            )
            actor_token = set_context(execution.context)
            try:
                return await _execute_tool_call_task(
                    di=di,
                    session_id=session_id,
                    context_id=context_id,
                    user_id=execution.context.user.user_id,
                    tool_name=content,
                    tool_args=tool_args,
                )
            finally:
                reset_context(actor_token)
    finally:
        reset_context(token)


@asynccontextmanager
async def schedule_run(company_id: str, schedule_task_id: str) -> AsyncGenerator[None, None]:
    try:
        yield
        scheduler_task = await PlatformScheduledTask.by_schedule_task_id(
            company_id=company_id,
            schedule_task_id=schedule_task_id,
        )
        logger.info(
            "flows.scheduled.task.executed.schedule_task_id", schedule_task_id=schedule_task_id
        )
        scheduler_status = ScheduledTaskStatus.PENDING
        if scheduler_task and scheduler_task.schedule_type == PlatformScheduleType.ONE_TIME:
            scheduler_status = ScheduledTaskStatus.EXECUTED
        _ = await PlatformScheduledTask.update_status_schedule_runs_and_error(
            company_id=company_id,
            schedule_task_id=schedule_task_id,
            status=scheduler_status,
            last_run_at=utcnow(),
            error_message=None,
        )
    except Exception as exc:
        await _fail_schedule(company_id, schedule_task_id, exc)
        raise


async def _fail_schedule(company_id: str, schedule_task_id: str, e: Exception) -> None:
    scheduler_task = await PlatformScheduledTask.by_schedule_task_id(
        company_id=company_id,
        schedule_task_id=schedule_task_id,
    )
    logger.error(
        "flows.scheduled.task.failed.schedule_task_id.error",
        schedule_task_id=schedule_task_id,
        error=e,
    )
    _ = await PlatformScheduledTask.update_status_schedule_runs_and_error(
        company_id=company_id,
        schedule_task_id=schedule_task_id,
        status=ScheduledTaskStatus.FAILED,
        error_message=str(e),
    )
    if scheduler_task and scheduler_task.schedule_id:
        try:
            settings = get_settings()
            source = get_schedule_source(settings.database.redis_url)
            await source.startup()
            _ = await source.delete_schedule(scheduler_task.schedule_id)
            logger.info("flows.schedule.failed_deleted", schedule_id=scheduler_task.schedule_id)
        except Exception as del_error:
            logger.warning("flows.schedule.delete_failed", error=str(del_error))


def scheduled_completion_notification(
    *, flow_id: str, session_id: str, task_id: str, response: str,
) -> Notification:
    return Notification(
        type=NotificationType.TASK_COMPLETED,
        presentation=PushPresentation(),
        title="Задача выполнена",
        message=response[:100] + ("..." if len(response) > 100 else ""),
        service="flows",
        action_url=f"/flows/{flow_id}/session/{session_id}",
        data={"flow_id": flow_id, "session_id": session_id, "task_id": task_id},
    )


async def notify_scheduled_completion(
    *,
    flow_id: str,
    session_id: str,
    task_id: str,
    initiator_user_id: str,
    response: str,
) -> None:
    notification = scheduled_completion_notification(
        flow_id=flow_id, session_id=session_id, task_id=task_id, response=response,
    )
    for target in await _resolve_escalation_targets(initiator_user_id):
        await notify_user(user_id=target, notification=notification)


async def _execute_tool_call_task(
    di: Di,
    session_id: str,
    context_id: str,
    user_id: str,
    tool_name: str,
    tool_args: ToolArguments,
) -> JsonObject:
    """Выполняет tool_call task — только инлайн-тулы из tool_repository."""
    tool = await di.tool_registry.materialize({"tool_id": tool_name})

    state = ExecutionState(
        task_id=str(uuid.uuid4()),
        context_id=context_id,
        user_id=user_id,
        session_id=session_id,
    )

    result = await tool.run(tool_args, state)

    return {
        "tool": tool_name,
        "args": tool_args,
        "result": require_json_value(result, "scheduled.tool_call.result"),
    }
