"""Срок ожидания устройства завершает вызовы через один надёжно сохранённый ход.

До первого захвата ждём 120 секунд. После захвата локальной волны у устройства
есть сутки на возврат с момента окончания аренды. Закрытие ожидания и запись
FlowDispatch фиксируются вместе. Доставку после сбоя повторяет общий relay.
"""

from __future__ import annotations

from a2a.types import Message, Part, Role

from apps.flows.di import Di
from apps.flows.src.models.client_tool_wave import ClientToolWave
from apps.flows.src.models.flow_dispatch import FlowDispatch, FlowRun
from apps.flows.src.services.client_tool_wave_events import publish_wave_phase
from apps.flows.src.tasks.dispatch import deliver_turn
from apps.flows.src.tasks.task_names import TASK_CLIENT_TOOLS_DEADLINE_TICK
from core.a2a.client_tools import CLIENT_TOOL_RESULTS_MEDIA_TYPE, ClientToolOutcome
from core.a2a.codec import value_from_json
from core.logging import get_logger
from core.models.context_models import Context
from core.tasks import platform_task
from core.types import JsonObject
from core.utils.time import format_instant, utcnow

logger = get_logger(__name__)


def _synthetic_cancelled_results_message(wave: ClientToolWave) -> Message:
    """client_tool_results со cancelled-исходом каждого вызова волны; message_id детерминирован."""
    results: list[JsonObject] = [
        {
            "tool_call_id": spec.tool_call_id,
            "outcome": ClientToolOutcome.CANCELLED.value,
            "output": "",
            "files": [],
        }
        for spec in wave.call_specs()
    ]
    return Message(
        message_id=f"deadline:{wave.parked_at.isoformat()}",
        role=Role.ROLE_USER,
        task_id=wave.task_id,
        context_id=wave.context_id,
        parts=[Part(data=value_from_json({"results": results}), media_type=CLIENT_TOOL_RESULTS_MEDIA_TYPE)],
    )


async def stage_wave_deadline(wave: ClientToolWave) -> FlowDispatch | None:
    if not wave.context_data:
        raise ValueError("client tool deadline requires the parked context")
    run = FlowRun(
        flow_id=wave.flow_id,
        session_id=wave.session_id,
        content="",
        branch_id=wave.branch_id,
        task_id=wave.task_id,
        context_id=wave.context_id,
        metadata={},
        message=_synthetic_cancelled_results_message(wave),
        is_resume=True,
        context=Context.from_dict(wave.context_data),
        background_kind="flow_task",
    )
    return await FlowDispatch.stage_client_tool_deadline(run, parked_at=wave.parked_at)


@platform_task(TASK_CLIENT_TOOLS_DEADLINE_TICK)
async def flows_client_tools_deadline_tick(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> JsonObject:
    """Тик дедлайна: просроченные незахваченные волны резюмируются синтетической отменой."""
    _ = schedule_task_id, company_id
    fired = skipped = failed = 0
    for wave in await ClientToolWave.list_due_by_deadline_asc(now=utcnow(), limit=100):
        try:
            dispatch = await stage_wave_deadline(wave)
            if dispatch is None:
                skipped += 1
                continue
            await publish_wave_phase(di.a2a_task_projection_service, company_id=wave.company_id, task_id=wave.task_id)
            await deliver_turn(dispatch)
        except Exception as exc:
            logger.error("flows.client_tools.deadline.enqueue_failed", task_id=wave.task_id, error=str(exc))
            failed += 1
            continue
        fired += 1
        logger.info(
            "flows.client_tools.deadline.fired",
            task_id=wave.task_id,
            deadline_at=format_instant(wave.deadline_at),
        )
    return {"fired": fired, "skipped": skipped, "failed": failed}
