"""Cron trigger lifecycle через единый platform scheduler control-plane."""

from __future__ import annotations

from datetime import datetime
from typing import override

from apps.flows.src.models import CronTriggerConfig, TriggerConfig, TriggerStatus, TriggerType
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.tasks.task_names import TASK_DISPATCH_CRON_TRIGGER
from apps.flows.src.triggers.executor import TriggerExecutor
from apps.flows.src.triggers.handlers.base import (
    BaseTriggerHandler,
    TriggerRegistrationError,
    TriggerValidationError,
)
from core.clients.scheduler_client import SchedulerClient
from core.context import get_context
from core.logging import get_logger
from core.scheduler.models import PlatformScheduleCreateRequest, PlatformScheduleType
from core.types import JsonObject
from core.utils.time import format_instant

logger = get_logger(__name__)


def cron_execution_trigger(trigger: TriggerConfig, config: CronTriggerConfig) -> TriggerConfig:
    """Trigger copy, где initial_content становится content при отсутствии явного mapping."""
    exec_trigger = trigger.model_copy(deep=True)
    if config.initial_content and "content" not in exec_trigger.output_mapping:
        exec_trigger.output_mapping = {
            **exec_trigger.output_mapping,
            "content": "@trigger:initial_content",
        }
    return exec_trigger


def cron_trigger_payload(
    *,
    config: CronTriggerConfig,
    schedule_task_id: str | None = None,
    logical_tick_at: datetime | None = None,
) -> JsonObject:
    payload: JsonObject = {
        "cron": config.cron,
        "timezone": config.timezone,
        "initial_content": config.initial_content,
        "initial_variables": config.initial_variables,
    }
    if schedule_task_id is not None:
        payload["schedule_task_id"] = schedule_task_id
    if logical_tick_at is not None:
        payload["logical_tick_at"] = format_instant(logical_tick_at)
    return payload


class CronTriggerHandler(BaseTriggerHandler):
    """Register/unregister cron trigger в platform scheduler."""

    trigger_type: TriggerType = TriggerType.CRON

    def __init__(
        self,
        base_url: str,
        *,
        scheduler_client: SchedulerClient,
        trigger_executor: TriggerExecutor,
    ) -> None:
        super().__init__(base_url)
        self._scheduler_client: SchedulerClient = scheduler_client
        self._executor: TriggerExecutor = trigger_executor

    @override
    async def register(self, flow_id: str, trigger: TriggerConfig) -> TriggerConfig:
        self._log_register(flow_id, trigger.trigger_id)
        try:
            config = CronTriggerConfig.model_validate(trigger.config)
        except Exception as exc:
            raise TriggerRegistrationError(
                trigger_type="cron",
                flow_id=flow_id,
                trigger_id=trigger.trigger_id,
                message=f"invalid CronTriggerConfig: {exc}",
            ) from exc

        if trigger.schedule_id:
            # Startup reconcile: control-plane row уже создан при authenticated save.
            # Повторная регистрация не должна плодить второе расписание.
            trigger.status = TriggerStatus.ACTIVE
            trigger.last_error = None
            return trigger

        ctx = get_context()
        if ctx is None or ctx.active_company is None:
            raise TriggerRegistrationError(
                trigger_type="cron",
                flow_id=flow_id,
                trigger_id=trigger.trigger_id,
                message="request context with active_company is required for initial cron registration",
            )
        created = await self._scheduler_client.create_schedule(
            PlatformScheduleCreateRequest(
                target_service="flows",
                task_name=TASK_DISPATCH_CRON_TRIGGER.name,
                queue_name=TASK_DISPATCH_CRON_TRIGGER.queue,
                schedule_type=PlatformScheduleType.CRON,
                cron=config.cron,
                timezone=config.timezone,
                payload={"flow_id": flow_id, "trigger_id": trigger.trigger_id},
            )
        )
        trigger.schedule_id = created.schedule_task_id
        trigger.status = TriggerStatus.ACTIVE
        trigger.last_error = None
        logger.info(
            "flows.cron.trigger.registered",
            flow_id=flow_id,
            trigger=trigger.trigger_id,
            schedule_task_id=created.schedule_task_id,
        )
        return trigger

    @override
    async def unregister(self, flow_id: str, trigger: TriggerConfig) -> None:
        self._log_unregister(flow_id, trigger.trigger_id)
        if trigger.schedule_id:
            _ = await self._scheduler_client.cancel_schedule(trigger.schedule_id)
        trigger.schedule_id = None
        trigger.status = TriggerStatus.INACTIVE
        trigger.last_error = None

    @override
    async def handle(self, flow_id: str, trigger_id: str, payload: JsonObject) -> JsonObject:
        """Manual fire через тот же executor; боевой вход — platform scheduler task."""
        flow_config = await FlowConfig.current_for_flow(flow_id)
        if flow_config is None:
            raise TriggerValidationError(f"Flow not found: {flow_id}")
        trigger = flow_config.triggers.get(trigger_id)
        if trigger is None:
            raise TriggerValidationError(f"Trigger not found: {trigger_id}")
        if trigger.type != TriggerType.CRON:
            raise TriggerValidationError(f"Trigger {trigger_id} is not cron")
        if not trigger.enabled:
            raise TriggerValidationError(f"Trigger {trigger_id} is disabled")
        config = CronTriggerConfig.model_validate(trigger.config)
        merged_payload = {**cron_trigger_payload(config=config), **payload}
        return await self._executor.execute(
            flow_id=flow_id,
            trigger=cron_execution_trigger(trigger, config),
            payload=merged_payload,
            metadata={"variables": config.initial_variables} if config.initial_variables else None,
        )


__all__ = ["CronTriggerHandler", "cron_execution_trigger", "cron_trigger_payload"]
