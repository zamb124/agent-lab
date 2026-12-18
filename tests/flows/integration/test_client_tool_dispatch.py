"""Client-tool dispatch: pending-волны пользователя, claim и release устройством.

Durable truth — строка ``client_tool_waves`` в flows БД (пишется в транзакции
RunTerminal); сервис из DI процесса читает её напрямую. Claim — lease в строке:
истёкший lease не держит волну, владелец забирает её заново (crash recovery).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta

import pytest
from a2a.types import Message, Task, TaskState, TaskStatus
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.a2a_projection import A2ATaskProjection, A2ATaskRepositoryError
from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimResponse,
    ClientToolReleaseResponse,
)
from apps.flows.src.models.client_tool_wave import (
    CLAIM_TTL_SECONDS,
    ClientToolWave,
    ClientToolWaveCloseReason,
    ClientToolWaveStatus,
)
from apps.flows.src.services.client_tool_wave_events import build_wave_phase_event
from apps.flows.src.tasks.client_tool_deadline_tasks import stage_wave_deadline
from apps.flows.src.tasks.dispatch import deliver
from core.a2a import mapping_from_struct
from core.a2a.client_tools import CLIENT_TOOL_RESULTS_MEDIA_TYPE, ClientToolCallSpec
from core.a2a.methods import CANCEL_TASK, SEND_MESSAGE
from core.clients.llm import MockLLM
from core.clients.llm.mock import MockLLMQueuedResponse
from core.errors.boundary import PlatformNotFoundError
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from core.utils.time import utcnow
from tests.fixtures.taskiq_timeouts import TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS
from tests.flows._a2a_v1 import A2A_HEADERS
from tests.flows.a2a_conformance.helpers.flows import delete_flow
from tests.flows.a2a_conformance.helpers.rpc import post_rpc, send_message


def _spec(task_id: str, revision: str | None = None) -> list[JsonObject]:
    return [
        ClientToolCallSpec(
            tool_call_id=f"call-{task_id}",
            name="local_read",
            arguments={"path": "a.txt"},
            workspace_revision=revision,
            node_id="main",
        ).model_dump(mode="json")
    ]


async def _park(
    task_id: str,
    *,
    company_id: str,
    user_id: str,
    device_name: str | None = None,
    round_id: str | None = None,
    revision: str | None = None,
) -> ClientToolWave:
    return await ClientToolWave.upsert_parked(
        task_id=task_id,
        company_id=company_id,
        user_id=user_id,
        session_id=f"flow-a:ctx-{task_id}",
        flow_id="flow-a",
        branch_id="default",
        context_id=f"ctx-{task_id}",
        calls=_spec(task_id if round_id is None else round_id, revision),
        question="Выполнить на компьютере?",
        device_name=device_name,
        context_data={},
    )


async def _clear(*task_ids: str) -> None:
    for task_id in task_ids:
        _ = await ClientToolWave.objects.filter(task_id=task_id).delete()


async def test_pending_list_is_scoped_to_user_and_company(
    di: FlowsDi, unique_id: str
) -> None:
    """Пользователь видит только свои волны своей компании, в порядке парковки, с текущим claim."""
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    early = f"t-early-{unique_id}"
    late = f"t-late-{unique_id}"
    foreign_user = f"t-u2-{unique_id}"
    foreign_company = f"t-c2-{unique_id}"
    _ = await _park(early, company_id=company_id, user_id=user_id)
    _ = await _park(late, company_id=company_id, user_id=user_id)
    _ = await _park(foreign_user, company_id=company_id, user_id=f"user2-{unique_id}")
    _ = await _park(foreign_company, company_id=f"co2-{unique_id}", user_id=user_id)
    try:
        claimed = await ClientToolWave.claim(task_id=late, lease_id="lease", device_name=f"laptop-{unique_id}", now=utcnow())
        assert claimed is not None

        pending = await di.client_tool_dispatch_service.list_pending(company_id=company_id, user_id=user_id)

        assert [(item.record.task_id, item.claimed_by) for item in pending.items] == [
            (early, None),
            (late, f"laptop-{unique_id}"),
        ]
        assert pending.items[0].record.task_id == early
        assert pending.items[0].record.device_name is None
    finally:
        await _clear(early, late, foreign_user, foreign_company)


async def test_same_device_executes_successive_waves_without_event_collision(unique_id: str) -> None:
    company = f"company-{unique_id}"
    task = Task(id=f"task-{unique_id}", context_id=unique_id, status=TaskStatus(state=TaskState.TASK_STATE_INPUT_REQUIRED))
    assert await A2ATaskProjection.ensure_task(
        company_id=company, session_id=unique_id, flow_id="assistant", owner_user_id=unique_id, task=task,
    )
    for number in (1, 2):
        current, sequence = await A2ATaskProjection.require_any_task_with_sequence(company_id=company, task_id=task.id)
        current.status.message.CopyFrom(Message(message_id=f"request-{number}"))
        for expected in (True, False):
            event = build_wave_phase_event(current, phase="executing", device_name="laptop", source_sequence=sequence)
            identity = mapping_from_struct(event.metadata)["platformEventId"]
            assert isinstance(identity, str)
            result = await A2ATaskProjection.append_event(company_id=company, event=event, event_identity=identity)
            assert result.was_created is expected
            assert result.sequence == sequence + 1
        delayed = build_wave_phase_event(current, phase="recovering", device_name="laptop", source_sequence=sequence)
        with pytest.raises(A2ATaskRepositoryError, match="outdated task snapshot"):
            _ = await A2ATaskProjection.append_event(
                company_id=company, event=delayed, event_identity=f"delayed:{sequence}", expected_sequence=sequence,
            )


@pytest.mark.parametrize(("device", "revision"), [(None, "on_device"), ("A", None)], ids=["desktop", "ide"])
async def test_recovery_of_local_results_stays_on_the_executing_device(
    unique_id: str, device: str | None, revision: str | None
) -> None:
    task = f"recovery-{unique_id}"
    now = utcnow()
    _ = await _park(task, company_id=f"company-{unique_id}", user_id=unique_id, device_name=device, revision=revision)
    try:
        first = await ClientToolWave.claim(task_id=task, lease_id="lease", device_name="A", now=now)
        assert first and first.device_name == "A"
        assert await ClientToolWave.refresh_claim(task_id=task, lease_id="lease", device_name="A", now=now)
        assert await ClientToolWave.release_claim(task_id=task, lease_id="lease", device_name="A", now=now)
        later = now + timedelta(hours=3)
        assert not await ClientToolWave.claim(task_id=task, lease_id="lease", device_name="B", now=later)
        resumed = await ClientToolWave.claim(task_id=task, lease_id="new", device_name="A", now=later)
        assert resumed and resumed.deadline_at >= later + timedelta(days=1)
    finally:
        await _clear(task)


async def test_claim_first_device_wins(di: FlowsDi, unique_id: str) -> None:
    """Действующая аренда исключает повторный запуск с любого устройства."""
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    task_id = f"t-claim-{unique_id}"
    _ = await _park(task_id, company_id=company_id, user_id=user_id)
    service = di.client_tool_dispatch_service
    try:
        first = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="lease", device_name="macbook-a")
        second = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="new", device_name="macbook-b")
        again = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="new", device_name="macbook-a")

        assert (first, second, again) == (
            ClientToolClaimResponse(granted=True, claimed_by="macbook-a"),
            ClientToolClaimResponse(granted=False, claimed_by="macbook-a"),
            ClientToolClaimResponse(granted=False, claimed_by="macbook-a"),
        )
    finally:
        await _clear(task_id)


async def test_window_and_dispatch_pump_share_one_lease(di: FlowsDi, unique_id: str) -> None:
    company_id, user_id, task_id = f"co-{unique_id}", f"user-{unique_id}", f"race-{unique_id}"
    _ = await _park(task_id, company_id=company_id, user_id=user_id, device_name="laptop")
    service = di.client_tool_dispatch_service
    try:
        leases = [str(attempt) for attempt in range(8)]
        replies = await asyncio.gather(*(
            service.claim(company_id=company_id, user_id=user_id, task_id=task_id, device_name="laptop", lease_id=lease)
            for lease in leases
        ))
        winners = [lease for lease, reply in zip(leases, replies, strict=True) if reply.granted]
        assert len(winners) == 1
        winner = winners[0]
        releases = await asyncio.gather(*(
            ClientToolWave.release_claim(task_id=task_id, device_name="laptop", lease_id=lease, now=utcnow())
            for lease in leases if lease != winner
        ))
        assert not any(releases)
        assert await ClientToolWave.refresh_claim(task_id=task_id, device_name="laptop", lease_id=winner, now=utcnow())
        assert await ClientToolWave.release_claim(task_id=task_id, device_name="laptop", lease_id=winner, now=utcnow())
    finally:
        await _clear(task_id)


async def test_reloaded_window_cannot_release_new_owner_on_same_device(unique_id: str) -> None:
    task = f"resume-{unique_id}"
    now = utcnow()
    try:
        _ = await _park(task, company_id="co", user_id=unique_id, device_name="pc", revision="folder")
        assert await ClientToolWave.claim(task_id=task, device_name="pc", lease_id="old", now=now)
        assert await ClientToolWave.release_claim(task_id=task, device_name="pc", lease_id="old", now=now)
        assert await ClientToolWave.claim(task_id=task, device_name="pc", lease_id="new", now=now)
        for stale in ("old", "other"):
            assert not await ClientToolWave.release_claim(task_id=task, device_name="pc", lease_id=stale, now=now)
            assert not await ClientToolWave.refresh_claim(task_id=task, device_name="pc", lease_id=stale, now=now)
        assert await ClientToolWave.refresh_claim(task_id=task, device_name="pc", lease_id="new", now=now)
        assert await ClientToolWave.release_claim(task_id=task, device_name="pc", lease_id="new", now=now)
    finally:
        await _clear(task)


async def test_next_wave_in_same_task_requires_its_own_claim(unique_id: str) -> None:
    company, user, task = f"co-{unique_id}", f"u-{unique_id}", f"rounds-{unique_id}"
    try:
        first = await _park(task, company_id=company, user_id=user)
        assert await ClientToolWave.claim(task_id=task, lease_id="lease", device_name="pc", now=utcnow())
        repeat = await _park(task, company_id=company, user_id=user)
        assert repeat.claimed_by == "pc" and repeat.lease_id == "lease"
        assert repeat.parked_at == first.parked_at
        second = await _park(task, company_id=company, user_id=user, round_id="second")
        assert second.claimed_by is None and second.lease_id is None
        assert second.calls == _spec("second")
        assert await ClientToolWave.claim(task_id=task, lease_id="second", device_name="pc", now=utcnow())
        assert not await ClientToolWave.release_claim(task_id=task, lease_id="lease", device_name="pc", now=utcnow())
    finally:
        await _clear(task)


async def test_wave_of_session_client_is_claimed_only_by_that_client(
    di: FlowsDi, unique_id: str
) -> None:
    """device_name волны закрепляет её за клиентом сессии: другое устройство владельца её не берёт."""
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    session_device = f"ide-{unique_id}"
    task_id = f"t-pin-{unique_id}"
    _ = await _park(task_id, company_id=company_id, user_id=user_id, device_name=session_device)
    service = di.client_tool_dispatch_service
    try:
        other = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="lease", device_name="macbook-b")
        own = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="lease", device_name=session_device)

        assert (other, own) == (
            ClientToolClaimResponse(granted=False, claimed_by=None),
            ClientToolClaimResponse(granted=True, claimed_by=session_device),
        )
    finally:
        await _clear(task_id)


async def test_release_only_by_claiming_device_then_wave_is_claimable_again(
    di: FlowsDi, unique_id: str
) -> None:
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    task_id = f"t-release-{unique_id}"
    _ = await _park(task_id, company_id=company_id, user_id=user_id)
    service = di.client_tool_dispatch_service
    try:
        _ = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="lease", device_name="macbook-a")

        intruder = await service.release(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="lease", device_name="intruder")
        owner = await service.release(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="lease", device_name="macbook-a")
        retry = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="new", device_name="macbook-b")

        assert (intruder, owner, retry) == (
            ClientToolReleaseResponse(released=False),
            ClientToolReleaseResponse(released=True),
            ClientToolClaimResponse(granted=True, claimed_by="macbook-b"),
        )
    finally:
        await _clear(task_id)


async def test_canceled_wave_rejects_late_device_operations(di: FlowsDi, unique_id: str) -> None:
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    task_id = f"t-canceled-{unique_id}"
    service = di.client_tool_dispatch_service
    _ = await _park(task_id, company_id=company_id, user_id=user_id)
    device = dict(company_id=company_id, user_id=user_id, task_id=task_id, lease_id="lease", device_name="macbook-a")
    try:
        assert (await service.claim(**device)).granted
        assert await ClientToolWave.close(task_id=task_id, reason=ClientToolWaveCloseReason.canceled)
        assert not (await service.refresh(**device)).refreshed
        assert not (await service.release(**device)).released
        assert await service.claim(**device) == ClientToolClaimResponse(granted=False, claimed_by=None)
        with pytest.raises(PlatformNotFoundError):
            _ = await service.refresh(**{**device, "user_id": f"other-{unique_id}"})
    finally:
        await _clear(task_id)


@pytest.mark.parametrize("action", ["claim", "release"])
async def test_foreign_wave_is_not_found(di: FlowsDi, unique_id: str, action: str) -> None:
    """Чужая волна неотличима от отсутствующей — и для другого пользователя, и для другой компании."""
    company_id = f"co-{unique_id}"
    task_id = f"t-foreign-{unique_id}"
    _ = await _park(task_id, company_id=company_id, user_id=f"owner-{unique_id}")
    service = di.client_tool_dispatch_service
    intruders = [(company_id, f"intruder-{unique_id}"), (f"co2-{unique_id}", f"owner-{unique_id}")]
    try:
        for intruder_company_id, intruder_user_id in intruders:
            with pytest.raises(PlatformNotFoundError, match="Client tools task not found"):
                if action == "claim":
                    _ = await service.claim(
                        company_id=intruder_company_id,
                        user_id=intruder_user_id,
                        task_id=task_id,
                        device_name="macbook-a",
                        lease_id="lease",
                    )
                else:
                    _ = await service.release(
                        company_id=intruder_company_id,
                        user_id=intruder_user_id,
                        task_id=task_id,
                        device_name="macbook-a",
                        lease_id="lease",
                    )

        wave = await ClientToolWave.by_task_id(task_id)
        assert wave is not None
        assert wave.claimed_by is None
    finally:
        await _clear(task_id)


async def test_refresh_claim_only_owner_extends(unique_id: str) -> None:
    """Keep-alive владельца продлевает lease; чужой refresh отклоняется, потерянный claim не воскрешает."""
    task_id = f"t-refresh-{unique_id}"
    _ = await _park(task_id, company_id=f"co-{unique_id}", user_id=f"user-{unique_id}")
    now = utcnow()
    try:
        assert await ClientToolWave.refresh_claim(task_id=task_id, lease_id="lease", device_name="macbook-a", now=now) is False

        assert await ClientToolWave.claim(task_id=task_id, lease_id="lease", device_name="macbook-a", now=now) is not None
        stored = await ClientToolWave.by_task_id(task_id)
        assert stored is not None and stored.claim_until is not None
        assert stored.claim_until == now + timedelta(seconds=CLAIM_TTL_SECONDS)
        assert stored.deadline_at > stored.claim_until > stored.parked_at
        assert await ClientToolWave.refresh_claim(task_id=task_id, lease_id="lease", device_name="macbook-a", now=now) is True
        assert await ClientToolWave.refresh_claim(task_id=task_id, lease_id="lease", device_name="macbook-b", now=now) is False

        assert await ClientToolWave.release_claim(task_id=task_id, lease_id="lease", device_name="macbook-a", now=now) is True
        assert await ClientToolWave.refresh_claim(task_id=task_id, lease_id="lease", device_name="macbook-a", now=now) is False
    finally:
        await _clear(task_id)


async def test_claim_lease_expiry_allows_recovery_by_same_device(unique_id: str) -> None:
    """Истёкший lease не держит волну: устройство забирает её заново (crash recovery pump'а)."""
    task_id = f"t-expiry-{unique_id}"
    _ = await _park(task_id, company_id=f"co-{unique_id}", user_id=f"user-{unique_id}")
    now = utcnow()
    try:
        assert await ClientToolWave.claim(task_id=task_id, lease_id="lease", device_name="macbook-a", now=now) is not None
        inside = now + timedelta(seconds=CLAIM_TTL_SECONDS - 1)
        assert await ClientToolWave.claim(task_id=task_id, lease_id="lease", device_name="macbook-b", now=inside) is None
        expired = now + timedelta(seconds=CLAIM_TTL_SECONDS)
        assert not await ClientToolWave.refresh_claim(task_id=task_id, lease_id="lease", device_name="macbook-a", now=expired)
        assert not await ClientToolWave.release_claim(task_id=task_id, lease_id="lease", device_name="macbook-a", now=expired)
        assert await ClientToolWave.claim(task_id=task_id, lease_id="new", device_name="macbook-a", now=expired) is not None
    finally:
        await _clear(task_id)


async def test_expired_deadline_wave_is_due_for_sweep(unique_id: str) -> None:
    """Незахваченная волна с просроченным дедлайном попадает в выборку sweeper'а, захваченная — нет."""
    free_id = f"t-due-{unique_id}"
    claimed_id = f"t-held-{unique_id}"
    _ = await _park(free_id, company_id=f"co-{unique_id}", user_id=f"user-{unique_id}")
    _ = await _park(claimed_id, company_id=f"co-{unique_id}", user_id=f"user-{unique_id}")
    now = utcnow()
    try:
        assert await ClientToolWave.claim(task_id=claimed_id, lease_id="lease", device_name="macbook-a", now=now) is not None
        # Переносим deadline в прошлое у обеих; захваченная держится живым lease.
        for task_id in (free_id, claimed_id):
            wave = await ClientToolWave.by_task_id(task_id)
            assert wave is not None
            wave.deadline_at = now - timedelta(seconds=1)
            _ = await wave.save()
        assert not await ClientToolWave.claim(task_id=free_id, lease_id="late", device_name="macbook-a", now=now)

        due_ids = [wave.task_id for wave in await ClientToolWave.list_due_by_deadline_asc(now=now)]

        assert free_id in due_ids
        assert claimed_id not in due_ids
    finally:
        await _clear(free_id, claimed_id)


_PENDING_URL = "/flows/api/v1/client-tools/pending"
_CLAIM_URL = "/flows/api/v1/client-tools/claim"
_RELEASE_URL = "/flows/api/v1/client-tools/release"

async def test_rest_claim_of_foreign_wave_is_404(
    client: AsyncClient, unique_id: str
) -> None:
    task_id = f"t-rest-foreign-{unique_id}"
    _ = await _park(task_id, company_id="system", user_id=f"owner-{unique_id}")

    response = await client.post(_CLAIM_URL, json={"task_id": task_id, "lease_id": "lease", "device_name": "macbook-a"})

    assert response.status_code == 404, response.text
    assert parse_json_object(response.content, "claim.error")["error_code"] == "not_found"
    await _clear(task_id)


async def _create_local_read_flow(client: AsyncClient, flow_id: str) -> None:
    response = await client.post(
        "/flows/api/v1/flows/",
        headers=A2A_HEADERS,
        json={
            "flow_id": flow_id,
            "name": "Client tools dispatch",
            "entry": "main",
            "nodes": {
                "main": {
                    "node_type": "llm_node",
                    "prompt": "Работай с файлами пользователя.",
                    "tools": [{"tool_id": "local_read"}],
                    "llm": {"provider": "mock", "model": "mock-gpt-4"},
                }
            },
            "edges": [{"from_node": "main", "to_node": None}],
        },
    )
    assert response.status_code == 200, response.text


def _pending_for_context(payload: JsonObject, context_id: str) -> list[JsonObject]:
    items = [require_json_object(item, "pending.item") for item in require_json_array(payload["items"], "pending.items")]
    return [
        item
        for item in items
        if require_json_object(item["record"], "pending.record")["context_id"] == context_id
    ]


async def test_parked_wave_carries_device_name_of_session_client(
    client: AsyncClient,
    mock_llm_with_queue: Callable[[list[MockLLMQueuedResponse]], MockLLM],
    unique_id: str,
) -> None:
    """Ход с metadata.device_name паркует волну за этим клиентом; REST pending/claim/release видят закрепление."""
    flow_id = f"client_tools_dispatch_{unique_id}"
    context_id = f"ctx-dispatch-{unique_id}"
    session_device = f"ide-{unique_id}"
    revision = "9cd86638-0639-4bfa-8bfc-9665e6e77a60"
    await _create_local_read_flow(client, flow_id)
    _ = mock_llm_with_queue([{"type": "tool_call", "tool": "local_read", "args": {"path": "notes.txt"}}])
    poll = await client.get(_PENDING_URL, params={"device_name": session_device})
    assert poll.status_code == 200, poll.text
    try:
        task = await send_message(
            client,
            flow_id,
            "прочитай notes.txt",
            context_id=context_id,
            metadata={"device_name": session_device, "workspace_revision": revision},
        )
        assert require_json_object(task["status"], "task.status")["state"] == "TASK_STATE_INPUT_REQUIRED"
        task_id = task["id"]
        assert isinstance(task_id, str)

        pending = await client.get(_PENDING_URL)
        assert pending.status_code == 200, pending.text
        [item] = _pending_for_context(parse_json_object(pending.content, "pending"), context_id)
        record = require_json_object(item["record"], "pending.record")
        calls = require_json_array(record["calls"], "pending.record.calls")
        assert require_json_object(calls[0], "pending.call")["workspace_revision"] == revision
        assert {
            "task_id": record["task_id"],
            "flow_id": record["flow_id"],
            "device_name": record["device_name"],
            "call_names": [require_json_object(call, "call")["name"] for call in calls],
            "claimed_by": item["claimed_by"],
        } == {
            "task_id": task_id,
            "flow_id": flow_id,
            "device_name": session_device,
            "call_names": ["local_read"],
            "claimed_by": None,
        }

        missing = await client.post(_CLAIM_URL, json={"task_id": task_id, "device_name": session_device})
        assert missing.status_code == 422, missing.text
        other = await client.post(_CLAIM_URL, json={"task_id": task_id, "lease_id": "lease", "device_name": f"laptop-{unique_id}"})
        own = await client.post(_CLAIM_URL, json={"task_id": task_id, "lease_id": "lease", "device_name": session_device})
        released = await client.post(_RELEASE_URL, json={"task_id": task_id, "lease_id": "lease", "device_name": session_device})
        assert [
            (other.status_code, parse_json_object(other.content, "claim.other")),
            (own.status_code, parse_json_object(own.content, "claim.own")),
            (released.status_code, parse_json_object(released.content, "release.own")),
        ] == [
            (200, {"granted": False, "claimed_by": None, "project_id": None}),
            (200, {"granted": True, "claimed_by": session_device, "project_id": None}),
            (200, {"released": True}),
        ]

        canceled = await post_rpc(client, flow_id, CANCEL_TASK, {"id": task_id})
        assert "error" not in canceled, canceled
        device = {"task_id": task_id, "lease_id": "lease", "device_name": session_device}
        for path, expected in (
            (_CLAIM_URL, {"granted": False, "claimed_by": None, "project_id": None}),
            ("/flows/api/v1/client-tools/refresh", {"refreshed": False}),
            (_RELEASE_URL, {"released": False}),
        ):
            late = await client.post(path, json=device)
            assert late.status_code == 200, late.text
            assert late.json() == expected
        after_cancel = await client.get(_PENDING_URL)
        assert _pending_for_context(parse_json_object(after_cancel.content, "pending"), context_id) == []
    finally:
        await delete_flow(client, flow_id)


@pytest.mark.real_taskiq
@pytest.mark.parametrize("finish", ["device", "deadline"])
async def test_only_current_delivery_can_resume_local_tools(
    client: AsyncClient,
    mock_llm_redis: Callable[[list[MockLLMQueuedResponse]], Awaitable[None]],
    unique_id: str,
    finish: str,
) -> None:
    """Потерянный ответ не завершает новую аренду. Два тика дают один ход в очереди."""
    flow_id, device = f"delivery_{unique_id}", f"mac-{unique_id}"
    await _create_local_read_flow(client, flow_id)
    try:
        await mock_llm_redis([
            {"type": "tool_call", "tool": "local_read", "args": {"path": "notes.txt"}},
            {"type": "text", "content": "finished exactly once"},
        ])
        poll = await client.get(_PENDING_URL, params={"device_name": device})
        assert poll.status_code == 200, poll.text
        task = await send_message(
            client, flow_id, "read notes.txt", context_id=unique_id,
            metadata={"device_name": device, "workspace_revision": "9cd86638-0639-4bfa-8bfc-9665e6e77a60"},
        )
        task_id = task["id"]
        assert isinstance(task_id, str)
        assert require_json_object(task["status"])["state"] == "TASK_STATE_INPUT_REQUIRED", task
        wave = await ClientToolWave.by_task_id(task_id)
        assert wave is not None
        [spec] = wave.call_specs()
        released_lease = {"task_id": task_id, "device_name": device, "lease_id": "old"}
        current = {**released_lease, "lease_id": "current"}

        async def submit(lease: dict[str, str] | None, name: str) -> JsonObject:
            data: JsonObject = {"results": [{"tool_call_id": spec.tool_call_id, "outcome": "ok", "output": name}]}
            if lease is not None:
                data["lease"] = {**lease}
            return await post_rpc(client, flow_id, SEND_MESSAGE, {"message": {
                "messageId": f"result-{name}-{unique_id}", "role": "ROLE_USER",
                "contextId": unique_id, "taskId": task_id,
                "parts": [{"mediaType": CLIENT_TOOL_RESULTS_MEDIA_TYPE, "data": data}],
            }})

        assert "error" in await submit(None, "unclaimed")
        assert (await client.post(_CLAIM_URL, json=released_lease)).json()["granted"]
        assert not await stage_wave_deadline(wave)
        assert (await client.post(_RELEASE_URL, json=released_lease)).json()["released"]
        assert (await client.post(_CLAIM_URL, json=current)).json()["granted"]
        assert "error" in await submit(released_lease, "stale")
        assert "error" in await submit({**current, "device_name": "other"}, "other")
        assert "error" in await submit({**current, "task_id": "other"}, "wrong-task")
        held = await ClientToolWave.by_task_id(task_id)
        assert held and held.lease_id == current["lease_id"]
        if finish == "device":
            response = await submit(current, "accepted")
            assert "error" not in response, response
            reason = ClientToolWaveCloseReason.results
        else:
            held.claim_until = utcnow() - timedelta(seconds=1)
            _ = await held.save()
            assert "error" in await submit(current, "expired")
            held.deadline_at = utcnow() - timedelta(seconds=1)
            _ = await held.save()
            attempts = await asyncio.gather(stage_wave_deadline(held), stage_wave_deadline(held))
            [dispatch] = [entry for entry in attempts if entry is not None]
            assert "error" in await submit(current, "after-deadline")
            job = await deliver(dispatch)
            result = await job.wait_result(timeout=TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS)
            assert not result.is_err, result.error
            reason = ClientToolWaveCloseReason.deadline
        closed = await ClientToolWave.by_task_id(task_id)
        assert closed and closed.status == ClientToolWaveStatus.closed
        assert closed.close_reason == reason
        snapshot, _ = await A2ATaskProjection.require_any_task_with_sequence(company_id=wave.company_id, task_id=task_id)
        assert snapshot.status.state == TaskState.TASK_STATE_COMPLETED
        assert not await stage_wave_deadline(wave)
        assert not (await client.post(_CLAIM_URL, json=current)).json()["granted"]
    finally:
        await delete_flow(client, flow_id)
