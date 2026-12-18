"""Durable outbox-события фаз волны client tools: executing / recovering / closing.

Фазовое событие обязано нести статус с message текущего interrupt'а задачи:
reducer проекции заменяет ``status`` целиком, и событие без message затёрло бы
вопрос и ``platform_interrupt`` metadata. Фаза кладётся и в message.metadata,
и в event.metadata — клиент читает ``platform_client_tools.phase`` из обоих.
"""

from __future__ import annotations

from a2a.types import Message, Task, TaskState, TaskStatus, TaskStatusUpdateEvent

from apps.flows.src.a2a.task_projection_service import A2ATaskProjectionService
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.client_tool_wave import (
    ClientToolWave,
    ClientToolWaveCloseReason,
    ClientToolWaveStatus,
)
from core.a2a import mapping_from_struct, struct_from_mapping
from core.logging import get_logger
from core.types import JsonObject
from core.utils.time import utcnow


def build_wave_phase_event(
    task: Task,
    *,
    phase: str,
    device_name: str | None = None,
    source_sequence: int,
) -> TaskStatusUpdateEvent:
    """TaskStatusUpdateEvent фазы волны с сохранённым interrupt-message задачи.

    Ключ отделяет последовательные волны одного задания на одном компьютере.
    Повтор одной фазы по тому же снимку проекции остаётся идемпотентным.
    """
    if phase.strip() == "":
        raise ValueError("phase is required")
    if source_sequence < 0:
        raise ValueError("source_sequence must be non-negative")
    event_identity = f"client_tools:{task.id}:{source_sequence}:{phase}"
    status = TaskStatus(state=TaskState.TASK_STATE_INPUT_REQUIRED)
    if task.status.HasField("message"):
        status.message.CopyFrom(task.status.message)
    else:
        status.message.CopyFrom(Message(message_id=f"client-tools-phase:{task.id}", parts=[]))

    phase_payload: JsonObject = {"phase": phase}
    if device_name is not None:
        phase_payload["device"] = device_name

    message_meta = (
        mapping_from_struct(status.message.metadata)
        if status.message.HasField("metadata")
        else {}
    )
    message_meta["platform_client_tools"] = phase_payload
    status.message.metadata.CopyFrom(struct_from_mapping(message_meta))

    event = TaskStatusUpdateEvent(
        task_id=task.id,
        context_id=task.context_id,
        status=status,
    )
    event.metadata.CopyFrom(
        struct_from_mapping(
            {
                "platformEventId": event_identity,
                "platform_client_tools": phase_payload,
                "platform_client_tools_continue": True,
            }
        )
    )
    return event


async def publish_wave_phase(
    projection: A2ATaskProjectionService, *, company_id: str, task_id: str,
) -> None:
    """Публикуем текущее состояние. Запоздалое событие не должно вернуть завершённую задачу в ожидание."""
    try:
        task, sequence = await A2ATaskProjection.require_any_task_with_sequence(company_id=company_id, task_id=task_id)
        if task.status.state != TaskState.TASK_STATE_INPUT_REQUIRED:
            return
        wave = await ClientToolWave.by_task_id(task_id)
        if wave is None or wave.company_id != company_id or wave.context_id != task.context_id:
            return
        device = wave.active_claim_owner(utcnow())
        if wave.status == ClientToolWaveStatus.pending:
            phase = "executing" if device else "recovering"
            device = device or wave.device_name
        elif wave.status == ClientToolWaveStatus.closing and wave.close_reason == ClientToolWaveCloseReason.deadline:
            phase = "closing"
        else:
            return
        event = build_wave_phase_event(task, phase=phase, device_name=device, source_sequence=sequence)
        _ = await projection.publish(company_id=company_id, event=event, expected_sequence=sequence)
    except Exception as exc:
        # Ошибка оповещения не отменяет уже зафиксированный захват или освобождение.
        get_logger(__name__).warning("flows.client_tools.phase_failed", task_id=task_id, error=str(exc))


__all__ = ["build_wave_phase_event", "publish_wave_phase"]
