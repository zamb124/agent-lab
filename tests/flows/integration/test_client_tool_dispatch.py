"""Client-tool dispatch: pending-волны пользователя, claim и release устройством.

Durable truth — строка ``client_tool_waves`` в flows БД (пишется в транзакции
RunTerminal); сервис из DI процесса читает её напрямую. Claim — lease в строке:
истёкший lease не держит волну, владелец забирает её заново (crash recovery).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimResponse,
    ClientToolReleaseResponse,
)
from apps.flows.src.models.client_tool_wave import (
    CLAIM_TTL_SECONDS,
    ClientToolWave,
    ClientToolWaveCloseReason,
)
from core.a2a.client_tools import ClientToolCallSpec
from core.a2a.methods import CANCEL_TASK
from core.clients.llm import MockLLM
from core.clients.llm.mock import MockLLMQueuedResponse
from core.errors.boundary import PlatformNotFoundError
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from core.utils.time import utcnow
from tests.flows._a2a_v1 import A2A_HEADERS
from tests.flows.a2a_conformance.helpers.flows import delete_flow
from tests.flows.a2a_conformance.helpers.rpc import post_rpc, send_message


def _spec(task_id: str) -> list[JsonObject]:
    return [
        ClientToolCallSpec(
            tool_call_id=f"call-{task_id}",
            name="local_read",
            arguments={"path": "a.txt"},
            node_id="main",
        ).model_dump(mode="json")
    ]


async def _park(
    task_id: str,
    *,
    company_id: str,
    user_id: str,
    device_name: str | None = None,
) -> ClientToolWave:
    return await ClientToolWave.upsert_parked(
        task_id=task_id,
        company_id=company_id,
        user_id=user_id,
        session_id=f"flow-a:ctx-{task_id}",
        flow_id="flow-a",
        branch_id="default",
        context_id=f"ctx-{task_id}",
        calls=_spec(task_id),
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
        claimed = await ClientToolWave.claim(task_id=late, device_name=f"laptop-{unique_id}", now=utcnow())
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


async def test_claim_first_device_wins(di: FlowsDi, unique_id: str) -> None:
    """Первое устройство закрепляет волну и может повторить claim до истечения аренды."""
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    task_id = f"t-claim-{unique_id}"
    _ = await _park(task_id, company_id=company_id, user_id=user_id)
    service = di.client_tool_dispatch_service
    try:
        first = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, device_name="macbook-a")
        second = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, device_name="macbook-b")
        again = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, device_name="macbook-a")

        assert (first, second, again) == (
            ClientToolClaimResponse(granted=True, claimed_by="macbook-a"),
            ClientToolClaimResponse(granted=False, claimed_by="macbook-a"),
            ClientToolClaimResponse(granted=True, claimed_by="macbook-a"),
        )
    finally:
        await _clear(task_id)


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
        other = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, device_name="macbook-b")
        own = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, device_name=session_device)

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
        _ = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, device_name="macbook-a")

        intruder = await service.release(company_id=company_id, user_id=user_id, task_id=task_id, device_name="intruder")
        owner = await service.release(company_id=company_id, user_id=user_id, task_id=task_id, device_name="macbook-a")
        retry = await service.claim(company_id=company_id, user_id=user_id, task_id=task_id, device_name="macbook-b")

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
    device = dict(company_id=company_id, user_id=user_id, task_id=task_id, device_name="macbook-a")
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
                    )
                else:
                    _ = await service.release(
                        company_id=intruder_company_id,
                        user_id=intruder_user_id,
                        task_id=task_id,
                        device_name="macbook-a",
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
        assert await ClientToolWave.refresh_claim(task_id=task_id, device_name="macbook-a", now=now) is False

        assert await ClientToolWave.claim(task_id=task_id, device_name="macbook-a", now=now) is not None
        stored = await ClientToolWave.by_task_id(task_id)
        assert stored is not None and stored.claim_until is not None
        assert stored.claim_until == now + timedelta(seconds=CLAIM_TTL_SECONDS)
        assert stored.deadline_at > stored.claim_until > stored.parked_at
        assert await ClientToolWave.refresh_claim(task_id=task_id, device_name="macbook-a", now=now) is True
        assert await ClientToolWave.refresh_claim(task_id=task_id, device_name="macbook-b", now=now) is False

        assert await ClientToolWave.release_claim(task_id=task_id, device_name="macbook-a", now=now) is True
        assert await ClientToolWave.refresh_claim(task_id=task_id, device_name="macbook-a", now=now) is False
    finally:
        await _clear(task_id)


async def test_claim_lease_expiry_allows_recovery_by_same_device(unique_id: str) -> None:
    """Истёкший lease не держит волну: устройство забирает её заново (crash recovery pump'а)."""
    task_id = f"t-expiry-{unique_id}"
    _ = await _park(task_id, company_id=f"co-{unique_id}", user_id=f"user-{unique_id}")
    now = utcnow()
    try:
        assert await ClientToolWave.claim(task_id=task_id, device_name="macbook-a", now=now) is not None
        # Чужое устройство внутри живого lease не проходит, после истечения — проходит.
        inside = now + timedelta(seconds=CLAIM_TTL_SECONDS - 1)
        assert await ClientToolWave.claim(task_id=task_id, device_name="macbook-b", now=inside) is None
        expired = now + timedelta(seconds=CLAIM_TTL_SECONDS + 1)
        assert await ClientToolWave.claim(task_id=task_id, device_name="macbook-a", now=expired) is not None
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
        # Переносим deadline в прошлое у обеих; захваченная держится живым lease.
        for task_id in (free_id, claimed_id):
            wave = await ClientToolWave.by_task_id(task_id)
            assert wave is not None
            wave.deadline_at = now - timedelta(seconds=1)
            _ = await wave.save()
        assert await ClientToolWave.claim(task_id=claimed_id, device_name="macbook-a", now=now) is not None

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

    response = await client.post(_CLAIM_URL, json={"task_id": task_id, "device_name": "macbook-a"})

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
            metadata={"device_name": session_device},
        )
        assert require_json_object(task["status"], "task.status")["state"] == "TASK_STATE_INPUT_REQUIRED"
        task_id = task["id"]
        assert isinstance(task_id, str)

        pending = await client.get(_PENDING_URL)
        assert pending.status_code == 200, pending.text
        [item] = _pending_for_context(parse_json_object(pending.content, "pending"), context_id)
        record = require_json_object(item["record"], "pending.record")
        calls = require_json_array(record["calls"], "pending.record.calls")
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

        other = await client.post(_CLAIM_URL, json={"task_id": task_id, "device_name": f"laptop-{unique_id}"})
        own = await client.post(_CLAIM_URL, json={"task_id": task_id, "device_name": session_device})
        released = await client.post(_RELEASE_URL, json={"task_id": task_id, "device_name": session_device})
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
        device = {"task_id": task_id, "device_name": session_device}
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
