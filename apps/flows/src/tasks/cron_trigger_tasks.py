"""Scheduler-fired dispatch cron triggers."""

from __future__ import annotations

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from croniter import croniter

from apps.flows.di import Di
from apps.flows.src.models import CronTriggerConfig, TriggerType
from apps.flows.src.models.a2a_projection.task_projection import A2ATaskProjection
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.tasks.task_names import TASK_DISPATCH_CRON_TRIGGER
from apps.flows.src.triggers.handlers.cron import cron_execution_trigger, cron_trigger_payload
from apps.flows.src.triggers.owner_identity import flow_owner_user
from core.context import reset_context, set_context
from core.context.job_context import build_job_context
from core.models.identity_models import Company
from core.tasks import platform_task
from core.types import JsonObject
from core.utils.time import utcnow

_CRON_TRIGGER_RUN_NAMESPACE = uuid.UUID("d393a0cf-51c7-4f35-b24f-56319b1b8db3")


def cron_trigger_run_id(
    *,
    company_id: str,
    flow_id: str,
    trigger_id: str,
    schedule_task_id: str,
    logical_tick_at: str,
) -> str:
    """Deterministic id logical cron tick; retry одного tick не создаёт второй run."""
    return str(
        uuid.uuid5(
            _CRON_TRIGGER_RUN_NAMESPACE,
            f"{company_id}:{flow_id}:{trigger_id}:{schedule_task_id}:{logical_tick_at}",
        )
    )


@platform_task(TASK_DISPATCH_CRON_TRIGGER)
async def dispatch_cron_trigger(
    *,
    company_id: str,
    schedule_task_id: str,
    flow_id: str,
    trigger_id: str,
    di: Di,
) -> JsonObject:
    company = await Company.get(company_id)
    if company is None:
        raise ValueError(f"cron trigger dispatch: company not found: {company_id}")
    owner = await flow_owner_user(di.authz_service, company_id=company_id, flow_id=flow_id)
    context = build_job_context(
        company=company,
        user=owner,
        host="",
        trace_id="",
        session_id=schedule_task_id,
        channel="trigger:cron",
    )
    token = set_context(context)
    try:
        flow_config = await FlowConfig.current_for_flow(flow_id)
        if flow_config is None:
            raise ValueError(f"cron trigger dispatch: flow not found: {flow_id}")
        trigger = flow_config.triggers.get(trigger_id)
        if trigger is None or trigger.type != TriggerType.CRON or not trigger.enabled:
            raise ValueError(f"cron trigger is missing, wrong type, or disabled: {trigger_id}")
        config = CronTriggerConfig.model_validate(trigger.config)

        now_in_tz = utcnow().astimezone(ZoneInfo(config.timezone))
        logical_tick = croniter(config.cron, now_in_tz).get_prev(datetime)
        run_id = cron_trigger_run_id(
            company_id=company_id,
            flow_id=flow_id,
            trigger_id=trigger_id,
            schedule_task_id=schedule_task_id,
            # В UUID входит локальное вхождение правила с его смещением.
            # Смена представления уже исполненного тика создаст второй запуск.
            logical_tick_at=logical_tick.isoformat(),
        )

        existing_task = await A2ATaskProjection.any_task_for_context(
            company_id=company_id,
            flow_id=flow_id,
            context_id=run_id,
            task_id=run_id,
        )
        if existing_task is not None:
            return {
                "status": "duplicate",
                "task_id": run_id,
                "context_id": run_id,
                "session_id": f"{flow_id}:{run_id}",
            }

        context.session_id = f"{flow_id}:{run_id}"
        payload = cron_trigger_payload(
            config=config,
            schedule_task_id=schedule_task_id,
            logical_tick_at=logical_tick,
        )
        return await di.trigger_executor.execute(
            flow_id=flow_id,
            trigger=cron_execution_trigger(trigger, config),
            payload=payload,
            user_id=owner.user_id,
            metadata={
                "cron_schedule_task_id": schedule_task_id,
                **({"variables": config.initial_variables} if config.initial_variables else {}),
            },
            task_id=run_id,
            context_id=run_id,
        )
    finally:
        reset_context(token)


__all__ = ["cron_trigger_run_id", "dispatch_cron_trigger"]
