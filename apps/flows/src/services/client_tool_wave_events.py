"""Durable outbox-события фаз волны client tools: executing / closing.

Фазовое событие обязано нести статус с message текущего interrupt'а задачи:
reducer проекции заменяет ``status`` целиком, и событие без message затёрло бы
вопрос и ``platform_interrupt`` metadata. Фаза кладётся и в message.metadata,
и в event.metadata — клиент читает ``platform_client_tools.phase`` из обоих.
"""

from __future__ import annotations

from a2a.types import Message, Task, TaskState, TaskStatus, TaskStatusUpdateEvent

from core.a2a import mapping_from_struct, struct_from_mapping
from core.types import JsonObject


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


__all__ = ["build_wave_phase_event"]
