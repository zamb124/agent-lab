"""
Упрощенный агент для тестов без зависимостей от core/agents.
Работает полностью автономно в InMemory режиме.
"""

from typing import override

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.types import (
    Artifact,
    Part,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)


class SimpleTestAgent(AgentExecutor):
    """Простой тестовый агент без зависимостей."""

    @override
    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Выполняет агента и возвращает простой ответ."""
        content = context.get_user_input()

        response = f"Echo: {content}"

        task_id = context.task_id
        context_id = context.context_id
        if task_id is None or context_id is None:
            raise ValueError("A2A RequestContext must contain task_id and context_id")

        artifact = Artifact(
            artifact_id="response",
            parts=[Part(text=response)],
            name="response",
        )

        await event_queue.enqueue_event(
            TaskArtifactUpdateEvent(
                task_id=task_id,
                context_id=context_id,
                artifact=artifact,
                append=False,
            )
        )

        await event_queue.enqueue_event(
            TaskStatusUpdateEvent(
                task_id=task_id,
                context_id=context_id,
                status=TaskStatus(state=TaskState.TASK_STATE_COMPLETED),
            )
        )

    @override
    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Отменяет выполнение."""
        task_id = context.task_id
        context_id = context.context_id
        if task_id is None or context_id is None:
            raise ValueError("A2A RequestContext must contain task_id and context_id")
        await event_queue.enqueue_event(
            TaskStatusUpdateEvent(
                task_id=task_id,
                context_id=context_id,
                status=TaskStatus(state=TaskState.TASK_STATE_CANCELED),
            )
        )
