"""HitlClient — HITL operator handoff registration for hitl_operator_task."""

from __future__ import annotations

from uuid import UUID

from apps.flows.src.models.hitl_schemas import HitlHandoffCommand
from apps.flows.src.services.hitl_work_item_service import HitlWorkItemService
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import HandoffMode
from core.worktracker.models import WorkItem


class HitlClient:
    """Регистрация HITL WorkItem + correlation для operator task interrupt."""

    _service: HitlWorkItemService

    def __init__(self, service: HitlWorkItemService) -> None:
        self._service = service

    async def register_handoff(
        self,
        state: ExecutionState,
        *,
        question: str,
        task_title: str,
        assignee_queue_slug: str,
        handoff_mode: HandoffMode,
        command: HitlHandoffCommand,
    ) -> tuple[UUID, str]:
        return await self._service.register_handoff(
            state,
            question=question,
            task_title=task_title,
            assignee_queue_slug=assignee_queue_slug,
            handoff_mode=handoff_mode,
            command=command,
        )

    async def consume_completed_handoff(
        self,
        state: ExecutionState,
        *,
        node_id: str,
    ) -> WorkItem | None:
        """Exactly-once consumption resume-сигнала; см. HitlWorkItemService."""
        return await self._service.consume_completed_handoff(state, node_id=node_id)
