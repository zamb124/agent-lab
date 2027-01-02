"""Граница A2A → PostgreSQL → TaskIQ. Конкурирующие транзакции на тестовой БД."""

import asyncio
import json
from datetime import timedelta

import pytest
from a2a.types import Message, Part, Role, TaskState
from httpx2 import AsyncClient
from pydantic import ValidationError

from apps.flows.src.a2a.ingress_message import canceled_event
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.flow_dispatch import FlowDispatch, FlowRun
from apps.flows.src.state.cancellation import CancellationToken
from core.clients.redis_client import RedisClient
from core.context import require_context
from core.files.file_ref import FileRef
from core.search.guest_quota import SearchReservation
from core.secrets.crypto import encrypt_secret
from core.types import parse_json_object, require_json_object
from core.utils.time import utcnow
from tests.fixtures.agreements import business_workspace

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles]


def _turn(unique_id: str):
    message = Message(
        role=Role.ROLE_USER, message_id=f"message-{unique_id}", parts=[Part(text="start")],
    )
    context = require_context()
    assert context.active_company is not None
    run = FlowRun(
        session_id=f"flow:{unique_id}", flow_id="flow", task_id=f"task-{unique_id}",
        context_id=unique_id, content="start",
        message=message, context=context, background_kind="flow_task",
    )
    return context.active_company.company_id, run, message


async def test_concurrent_turn_has_one_delivery_and_one_consumer(unique_id: str) -> None:
    company_id, run, message = _turn(unique_id)

    async def send():
        return await FlowDispatch.accept_turn(run)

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
        _ = await send()
    saved = await A2ATaskProjection.any_task_in_company(company_id=company_id, task_id=run.task_id)
    assert saved is not None and [item.parts[0].text for item in saved.history] == ["start"]


async def test_search_claim_rolls_back_with_dispatch_and_only_one_task_can_win(unique_id: str) -> None:
    _, original, message = _turn(unique_id)
    _ = await FlowDispatch.accept_turn(original)
    message.parts[0].text = "conflicting turn"
    key, remaining = await SearchReservation.reserve(client=unique_id, mode="research", run_id="run", ttl=300)
    assert remaining == 15 and key

    class AlreadySpent(Exception):
        pass

    async def claim() -> None:
        if not await SearchReservation.consume(key):
            raise AlreadySpent

    with pytest.raises(ValueError, match="messageId"):
        _ = await FlowDispatch.accept_turn(original, before_accept=claim)
    assert await SearchReservation.reserve(
        client=unique_id, mode="research", run_id="run", ttl=300,
    ) == (key, remaining)

    async def submit(run: FlowRun) -> bool:
        try:
            _, _, accepted = await FlowDispatch.accept_turn(run, before_accept=claim)
        except AlreadySpent:
            assert not await A2ATaskProjection.objects.filter(task_id=run.task_id).exists()
            return False
        assert accepted is not None
        return True

    candidates = [_turn(f"{unique_id}-{index}")[1] for index in range(6)]
    assert sum(await asyncio.gather(*(submit(run) for run in candidates))) == 1
    assert await SearchReservation.reserve(
        client=unique_id, mode="research", run_id="run", ttl=300,
    ) == (None, -2)


async def test_search_reservation_limits_and_expired_reference(unique_id: str) -> None:
    async def reserve(run_id: str) -> tuple[str | None, int]:
        return await SearchReservation.reserve(client=unique_id, mode="research", run_id=run_id, ttl=300)

    attempts = await asyncio.gather(*(reserve(str(index)) for index in range(9)))
    assert sorted(remaining for _, remaining in attempts) == [-1] * 5 + [0, 5, 10, 15]
    slot, expired = next((index, key) for index, (key, _) in enumerate(attempts) if key)
    _ = await SearchReservation.objects.filter(reservation_id=expired).update(
        expires_at=utcnow() - timedelta(seconds=1), returning=False, using="flows",
    )
    renewed, remaining = await reserve(str(slot))
    assert renewed and renewed != expired and remaining == 0
    assert not await SearchReservation.consume(expired)
    assert await SearchReservation.consume(renewed)


async def test_relay_recovers_committed_turn_without_initial_publish(unique_id: str) -> None:
    _, run, _ = _turn(unique_id)
    _, _, dispatch = await FlowDispatch.accept_turn(run)
    assert dispatch is not None
    # Keep both reservations behind the live relay and other workers' queued turns.
    now = utcnow() - timedelta(days=1)
    _ = await FlowDispatch.objects.filter(dispatch_id=dispatch.dispatch_id).update(
        returning=False, using="flows", deliver_at=now - timedelta(seconds=1),
    )
    first, second = await asyncio.gather(
        FlowDispatch.reserve_due_by_deliver_at_asc(now=now),
        FlowDispatch.reserve_due_by_deliver_at_asc(now=now),
    )
    assert [d.dispatch_id for d in first + second].count(dispatch.dispatch_id) == 1
    assert await FlowDispatch.claim(session_id=run.session_id, dispatch_id=dispatch.dispatch_id) == run


async def test_cancel_fences_queued_turn_and_internal_continuation(unique_id: str) -> None:
    company_id, run, _ = _turn(unique_id)
    _, _, turn = await FlowDispatch.accept_turn(run)
    assert turn is not None
    continuation = await FlowDispatch.stage(run.model_copy(update={"message": None, "is_resume": True}))
    _ = await A2ATaskProjection.append_event(
        company_id=company_id,
        event_identity=f"terminal:{run.task_id}:canceled",
        event=canceled_event(run.task_id, run.context_id),
    )
    for dispatch in (turn, continuation):
        assert await FlowDispatch.claim(session_id=run.session_id, dispatch_id=dispatch.dispatch_id) is None
    assert not await FlowDispatch.objects.filter(dispatch_id=continuation.dispatch_id).exists()
    receipt = await FlowDispatch.objects.filter(dispatch_id=turn.dispatch_id).get()
    assert receipt.command_encrypted is None


async def test_claim_validates_full_command_before_consuming_it(unique_id: str) -> None:
    _, run, original = _turn(unique_id)
    run.context = run.context.model_copy(deep=True)
    run.context.state = {"runtime": True}
    run.context.flow_config = {"excluded": True}
    run.context.auth_token = "test-only-transport"
    run.files = [FileRef(file_id=unique_id, original_name="a.txt", content_type="text/plain", file_size=4)]
    with pytest.raises(ValueError, match="accept_turn"):
        _ = await FlowDispatch.stage(run)
    assert not await FlowDispatch.objects.filter(task_id=run.task_id).exists()
    _, _, row = await FlowDispatch.accept_turn(run)
    assert row is not None
    assert row.command_encrypted and run.context.auth_token not in row.command_encrypted
    broken = parse_json_object(run.model_dump_json())
    saved_context = require_json_object(broken["context"])
    broken["context"] = saved_context
    issued_at = saved_context.pop("issued_at")
    with pytest.raises(ValidationError, match="issued_at"):
        _ = FlowRun.model_validate_json(json.dumps(broken))
    saved_context["issued_at"] = issued_at
    broken["files"] = [{}]
    _ = await FlowDispatch.objects.filter(dispatch_id=row.dispatch_id).update(
        returning=False, using="flows", command_encrypted=encrypt_secret(json.dumps(broken)),
    )
    with pytest.raises(ValidationError, match="files"):
        _ = await FlowDispatch.claim(session_id=run.session_id, dispatch_id=row.dispatch_id)
    pending = await FlowDispatch.get(row.dispatch_id)
    assert pending is not None and pending.command_encrypted and pending.deliver_at
    _ = await FlowDispatch.objects.filter(dispatch_id=row.dispatch_id).update(
        returning=False, using="flows", command_encrypted=row.command_encrypted,
    )
    received = await FlowDispatch.claim(session_id=run.session_id, dispatch_id=row.dispatch_id)
    assert received is not None and received.message == original
    assert received.files == run.files and received.files[0].file_id == unique_id
    assert received.context.auth_token == run.context.auth_token
    assert received.context.state is None and received.context.flow_config is None


@pytest.mark.usefixtures("auth_headers_system")
@pytest.mark.parametrize("restore", (False, True))
async def test_mandate_revocation_fences_pending_and_running_turns(
    frontend_client_http: AsyncClient, auth_headers: dict[str, str],
    platform_redis_client: RedisClient, unique_id: str, restore: bool,
) -> None:
    workspace = await business_workspace(frontend_client_http, auth_headers, unique_id)
    with workspace.as_owner():
        company_id, run, _ = _turn(unique_id)
        _, _, dispatch = await FlowDispatch.accept_turn(run)
        assert dispatch
        running = CancellationToken(f"running-{unique_id}", platform_redis_client, check_interval=0)
        assert not await running.is_cancelled()
        await workspace.hold(True)
        if restore:
            await workspace.hold(False)
        assert await running.is_cancelled()
        assert await FlowDispatch.claim(session_id=run.session_id, dispatch_id=dispatch.dispatch_id) is None
        task = await A2ATaskProjection.any_task_in_company(company_id=company_id, task_id=run.task_id)
        assert task and task.status.state == TaskState.TASK_STATE_CANCELED
        assert not await FlowDispatch.admit_execution(run.context, task_id=run.task_id, context_id=run.context_id)
        assert await FlowDispatch.claim(session_id=run.session_id, dispatch_id=dispatch.dispatch_id) is None
    if restore:
        with workspace.as_owner():
            fresh = CancellationToken(f"fresh-{unique_id}", platform_redis_client)
            assert not await fresh.is_cancelled()
