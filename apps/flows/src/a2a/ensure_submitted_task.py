"""Ensure durable A2A Task projection exists before stream event append."""

from __future__ import annotations

from a2a.types import Message

from apps.flows.src.a2a.ingress_message import resolve_ingress_input_message, submitted_task
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.state import ExecutionState


async def ensure_submitted_a2a_task(
    *,
    company_id: str,
    state: ExecutionState,
    input_message: Message | None = None,
    content: str | None = None,
) -> None:
    """Create SUBMITTED Task snapshot once for the current execution identity.

    Channel ingress and direct ``Flow.run`` / ``LlmNodeRunner`` paths both emit
    durable stream events. Append requires the Task row; prefer
    ``Emitter.create_ensured`` so ensure and emitter construction stay one contract.

    ``Task.history`` — только сообщения этого Task: на момент создания это одно
    ingress user-сообщение хода verbatim. Переписка контекста в новый Task не
    копируется — это склейка Tasks по ``created_at ASC``.
    """
    owner_user_id = state.initiator_user_id or state.user_id
    if await A2ATaskProjection.any_task_id_matches_scope(
        company_id=company_id,
        task_id=state.task_id,
        session_id=state.session_id,
        flow_id=state.session_flow_id,
        context_id=state.context_id,
        owner_user_id=owner_user_id,
    ):
        return

    raw_text = content if content is not None else state.content
    text = raw_text if isinstance(raw_text, str) else ""
    resolved = resolve_ingress_input_message(input_message, text, state.task_id)
    task = submitted_task(state.task_id, state.context_id, resolved)
    _ = await A2ATaskProjection.ensure_task(
        company_id=company_id,
        session_id=state.session_id,
        flow_id=state.session_flow_id,
        owner_user_id=owner_user_id,
        task=task,
        execution_branch_id=state.durable_execution_branch_id,
        flow_config_version=state.flow_config_version,
        input_message_id=resolved.message_id if resolved is not None else None,
    )


__all__ = ["ensure_submitted_a2a_task"]
