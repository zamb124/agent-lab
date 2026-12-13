"""События A2A в памяти."""

from typing import override

from a2a.types import Message
from a2a.types.a2a_pb2 import ROLE_USER

from apps.flows.src.state import ExecutionState

from .base import BaseEmitter, StreamEvent


class InMemoryEmitter(BaseEmitter):
    """
    In-memory Emitter - хранит события в списке.

    Используется для внешних агентов, которые не требуют Redis Pub/Sub.
    События можно получить через свойство `events`.

    Примеры:
        >>> emitter = InMemoryEmitter(state)
        >>> await emitter.emit_text("Hello")
        >>> print(emitter.events)  # [TaskArtifactUpdateEvent(...)]
    """

    _events: list[StreamEvent]

    def __init__(self, state: ExecutionState):
        super().__init__(state)
        self._events = []
        self.history_messages: list[Message] = []

    @property
    def events(self) -> list[StreamEvent]:
        """Возвращает все опубликованные события."""
        return self._events

    def clear(self) -> None:
        """Очищает список событий."""
        self._events.clear()

    @override
    async def append_task_history(self, message: Message) -> None:
        if message.role == ROLE_USER:
            raise RuntimeError(
                "user messages enter Task history only through channel ingress"
            )
        self.history_messages.append(message)

    @override
    async def _publish(self, event: StreamEvent) -> None:
        """Сохраняет событие в список."""
        self._events.append(event)


__all__ = ["InMemoryEmitter"]
