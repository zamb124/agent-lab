"""Граница A2A → PostgreSQL → TaskIQ. Конкурирующие транзакции на тестовой БД."""

import asyncio
from datetime import timedelta

import pytest
from a2a.types import Message, Part, Role, TaskState

from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.flow_dispatch import FlowDispatch, FlowRun
from core.a2a import message_to_json_dict
from core.context import require_context
from core.utils.time import utcnow

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles]


def _turn(unique_id: str):
    message = Message(
        role=Role.ROLE_USER, message_id=f"message-{unique_id}", parts=[Part(text="start")],
    )
    context = require_context()
    assert context.active_company is not None
    run = FlowRun(
        session_id=f"flow:{unique_id}", flow_id="flow", task_id=f"task-{unique_id}",
        context_id=unique_id, user_id=context.user.user_id, content="start",
        message=message_to_json_dict(message), context_data=context.to_dict(), background_kind="flow_task",
    )
    return context.active_company.company_id, run, message


async def test_concurrent_turn_has_one_delivery_and_one_consumer(unique_id: str) -> None:
    company_id, run, message = _turn(unique_id)

    async def send():
        return await FlowDispatch.accept_turn(
            run.model_copy(update={"message": message_to_json_dict(message)}), company_id=company_id,
        )

    accepted = await asyncio.gather(send(), send())
    for task, cursor, _ in accepted:
        assert task.status.state == TaskState.TASK_STATE_SUBMITTED
        assert cursor == 0
        assert [item.message_id for item in task.history] == [message.message_id]
    dispatch, = [row for _, _, row in accepted if row is not None]
    assert await FlowDispatch.claim(session_id="other", dispatch_id=dispatch.dispatch_id) is None

    async def receive():
        return await FlowDispatch.claim(session_id=run.session_id, dispatch_id=dispatch.dispatch_id)

    workers = await asyncio.gather(receive(), receive())
    assert workers.count(None) == workers.count(run) == 1
    receipt = await FlowDispatch.get(dispatch.dispatch_id)
    assert receipt is not None and receipt.command_encrypted is None and receipt.deliver_at is None
    _, _, retry = await send()
    assert retry is None
    message.parts[0].text = "conflicting turn"
    with pytest.raises(ValueError, match="messageId"):
        await send()
    saved = await A2ATaskProjection.any_task_in_company(company_id=company_id, task_id=run.task_id)
    assert saved is not None and [item.parts[0].text for item in saved.history] == ["start"]


async def test_relay_recovers_committed_turn_without_initial_publish(unique_id: str) -> None:
    company_id, run, _ = _turn(unique_id)
    _, _, dispatch = await FlowDispatch.accept_turn(run, company_id=company_id)
    assert dispatch is not None
    now = utcnow()
    _ = await FlowDispatch.objects.filter(dispatch_id=dispatch.dispatch_id).update(
        returning=False, using="flows", deliver_at=now - timedelta(seconds=1),
    )
    first, second = await asyncio.gather(
        FlowDispatch.reserve_due_by_deliver_at_asc(now=now),
        FlowDispatch.reserve_due_by_deliver_at_asc(now=now),
    )
    assert [d.dispatch_id for d in first + second].count(dispatch.dispatch_id) == 1
    assert await FlowDispatch.claim(session_id=run.session_id, dispatch_id=dispatch.dispatch_id) == run
