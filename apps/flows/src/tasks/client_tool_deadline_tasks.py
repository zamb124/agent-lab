"""Sweeper дедлайна волн client tools: незахваченная волна закрывается синтетическим резюмом.

Первый захват ожидается 120 с. После захвата локальной волны с привязкой папки
модель ClientToolWave даёт устройству сутки на возврат с момента окончания аренды. Просроченная волна переводится в ``closing`` атомарно (``begin_closing``)
и резюмируется синтетическим client_tool_results с cancelled-исходом каждого вызова:
модель в том же ходу читает отмену и отвечает пользователю, terminal-проекция закрывает
строку волны. Гонка с поздним коммитом Desktop решается дедлайном — строка уже closing.
"""

from __future__ import annotations

from datetime import datetime, timezone

from a2a.types import Message, Part, Role

from apps.flows.di import Di
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.client_tool_wave import (
    ClientToolWave,
    ClientToolWaveCloseReason,
    ClientToolWaveStatus,
)
from apps.flows.src.models.flow_dispatch import FlowRun
from apps.flows.src.services.client_tool_wave_events import build_wave_phase_event
from apps.flows.src.tasks.dispatch import enqueue_continuation
from apps.flows.src.tasks.task_names import TASK_CLIENT_TOOLS_DEADLINE_TICK
from core.a2a import message_to_json_dict
from core.a2a.client_tools import CLIENT_TOOL_RESULTS_MEDIA_TYPE, ClientToolOutcome
from core.a2a.codec import value_from_json
from core.logging import get_logger
from core.tasks import platform_task
from core.types import JsonObject

logger = get_logger(__name__)


def _synthetic_cancelled_results_message(wave: ClientToolWave) -> JsonObject:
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
    message = Message(
        message_id=f"deadline:{wave.task_id}",
        role=Role.ROLE_USER,
        task_id=wave.task_id,
        context_id=wave.context_id,
        parts=[Part(data=value_from_json({"results": results}), media_type=CLIENT_TOOL_RESULTS_MEDIA_TYPE)],
    )
    return message_to_json_dict(message)


async def _resume_wave_after_deadline(wave: ClientToolWave) -> bool:
    """Поставить резюм волны синтетическими cancelled-результатами. Успех постановки — True."""
    if not wave.context_data:
        logger.error(
            "flows.client_tools.deadline.no_context",
            task_id=wave.task_id,
        )
        return False
    _ = await enqueue_continuation(FlowRun(
        flow_id=wave.flow_id,
        session_id=wave.session_id,
        user_id=wave.user_id,
        content="",
        branch_id=wave.branch_id,
        channel="a2a",
        task_id=wave.task_id,
        context_id=wave.context_id,
        metadata={},
        message=_synthetic_cancelled_results_message(wave),
        is_resume=True,
        files=[],
        context_data=wave.context_data,
        background_kind="flow_task",
    ))
    return True



async def _publish_wave_closing(di: Di, wave: ClientToolWave) -> None:
    """Durable outbox-событие фазы closing: браузер перерисовывает баннер «закрывается»."""
    try:
        task, sequence = await A2ATaskProjection.require_any_task_with_sequence(
            company_id=wave.company_id,
            task_id=wave.task_id,
        )
        _ = await di.a2a_task_projection_service.publish(
            company_id=wave.company_id,
            event=build_wave_phase_event(
                task,
                phase="closing",
                source_sequence=sequence,
            ),
        )
    except Exception as exc:
        # Публикация статуса не блокирует дедлайн: событие observability-grade,
        # терминальные события резюма всё равно покажут исход.
        logger.warning(
            "flows.client_tools.deadline.closing_event_failed",
            task_id=wave.task_id,
            error=str(exc),
        )

@platform_task(TASK_CLIENT_TOOLS_DEADLINE_TICK)
async def flows_client_tools_deadline_tick(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> JsonObject:
    """Тик дедлайна: просроченные незахваченные волны резюмируются синтетической отменой."""
    _ = schedule_task_id, company_id
    now = datetime.now(timezone.utc)
    fired = skipped = failed = 0
    for wave in await ClientToolWave.list_due_by_deadline_asc(now=now, limit=100):
        if wave.status == ClientToolWaveStatus.pending:
            closing = await ClientToolWave.begin_closing(
                task_id=wave.task_id,
                reason=ClientToolWaveCloseReason.deadline,
            )
            if not closing:
                skipped += 1
                continue
        if wave.status == ClientToolWaveStatus.pending:
            await _publish_wave_closing(di, wave)
        try:
            enqueued = await _resume_wave_after_deadline(wave)
        except Exception as exc:
            # Строка остаётся closing — следующий тик повторит (резюм идемпотентен).
            logger.error(
                "flows.client_tools.deadline.enqueue_failed",
                task_id=wave.task_id,
                error=str(exc),
            )
            failed += 1
            continue
        if not enqueued:
            failed += 1
            continue
        fired += 1
        logger.info(
            "flows.client_tools.deadline.fired",
            task_id=wave.task_id,
            deadline_at=wave.deadline_at.isoformat(),
        )
    return {"fired": fired, "skipped": skipped, "failed": failed}
