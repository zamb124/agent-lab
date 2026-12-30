"""Канон ingress user-сообщения хода: единственная запись ROLE_USER в публичной истории Task.

Ingress-канал пишет входящее Message хода verbatim (с file Parts) до постановки
задачи. Runtime-копия в ``state.messages`` — только LLM-контекст и несёт тот же
``message_id``, поэтому replay и повторная постановка идемпотентны.
"""

from __future__ import annotations

from a2a.types import Message, Part, Role, Task, TaskState, TaskStatus, TaskStatusUpdateEvent

from apps.flows.src.message_identity import turn_message_id
from core.a2a import make_task_status, set_task_status_state
from core.a2a.client_tools import client_tool_results_from_message
from core.a2a.codec import struct_from_mapping


def canceled_status(task_id: str) -> TaskStatus:
    """CancelTask и воркер могут одновременно зафиксировать одну и ту же отмену."""
    return make_task_status(
        TaskState.TASK_STATE_CANCELED,
        message=Message(
            message_id=f"status:{task_id}:canceled",
            role=Role.ROLE_AGENT,
            parts=[Part(text="Task cancelled")],
        ),
    )


def canceled_event(task_id: str, context_id: str) -> TaskStatusUpdateEvent:
    event = TaskStatusUpdateEvent(task_id=task_id, context_id=context_id, status=canceled_status(task_id))
    event.metadata.CopyFrom(struct_from_mapping({"platformEventId": f"terminal:{task_id}:canceled"}))
    return event


def ingress_input_message_id(message: Message | None, content: str, task_id: str) -> str:
    """Детерминированный id user-сообщения хода.

    Входящее A2A Message задаёт id verbatim. Внутренние продолжения без Message
    используют хеш содержимого, чтобы ensure в
    API-процессе и в worker давали один id при повторной постановке.
    """
    return turn_message_id(message.message_id if message is not None else None, content, task_id)


def resolve_ingress_input_message(
    message: Message | None,
    content: str,
    task_id: str,
) -> Message | None:
    """Message хода для публичной истории Task либо None, если писать нечего.

    Client-tool-results — протокольный ответ клиентского моста, а не реплика
    пользователя: в историю не попадает. Внутренние продолжения без Message получают
    синтетическое text-сообщение с content-hash id.
    """
    if message is not None:
        if client_tool_results_from_message(message) is not None:
            return None
        resolved = Message()
        resolved.CopyFrom(message)
    else:
        resolved = Message(
            role=Role.ROLE_USER,
            parts=[Part(text=content)],
        )
    resolved.message_id = ingress_input_message_id(message, content, task_id)
    return resolved


def submitted_task(task_id: str, context_id: str, resolved: Message | None) -> Task:
    """Первый снимок содержит только сообщение текущего хода."""
    history: list[Message] = []
    if resolved is not None:
        resolved.task_id = task_id
        resolved.context_id = context_id
        history.append(resolved)

    submitted_status = TaskStatus(
        message=Message(
            message_id=f"status:{task_id}:submitted",
            role=Role.ROLE_AGENT,
            parts=[Part(text="Task submitted")],
        )
    )
    set_task_status_state(submitted_status, TaskState.TASK_STATE_SUBMITTED)
    return Task(
        id=task_id,
        context_id=context_id,
        status=submitted_status,
        history=history,
    )
