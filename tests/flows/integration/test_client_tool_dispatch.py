"""Client-tool dispatch: pending-волны пользователя, claim и release устройством.

Индекс — ephemeral проекция parked-волн в Redis тест-стека, durable truth — interrupt
в ExecutionState. Сервис из DI процесса; записи пишет тот же store, что и канал.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimResponse,
    ClientToolPendingRecord,
    ClientToolReleaseResponse,
)
from apps.flows.src.services.client_tool_dispatch import ClientToolDispatchStore
from core.a2a.client_tools import ClientToolCallSpec
from core.a2a.methods import CANCEL_TASK
from core.clients.llm import MockLLM
from core.clients.llm.mock import MockLLMQueuedResponse
from core.errors.boundary import PlatformNotFoundError
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from tests.flows._a2a_v1 import A2A_HEADERS
from tests.flows.a2a_conformance.helpers.flows import delete_flow
from tests.flows.a2a_conformance.helpers.rpc import post_rpc, send_message

_PENDING_URL = "/flows/api/v1/client-tools/pending"
_CLAIM_URL = "/flows/api/v1/client-tools/claim"
_RELEASE_URL = "/flows/api/v1/client-tools/release"


def _record(
    task_id: str,
    *,
    company_id: str,
    user_id: str,
    device_name: str | None = None,
    created_at: str = "2026-01-01T00:00:00+00:00",
) -> ClientToolPendingRecord:
    return ClientToolPendingRecord(
        task_id=task_id,
        context_id=f"ctx-{task_id}",
        session_id=f"flow-a:ctx-{task_id}",
        flow_id="flow-a",
        user_id=user_id,
        company_id=company_id,
        question="Выполнить на компьютере?",
        calls=[
            ClientToolCallSpec(
                tool_call_id=f"call-{task_id}",
                name="local_read",
                arguments={"path": "a.txt"},
                node_id="main",
            )
        ],
        device_name=device_name,
        created_at=created_at,
    )


@pytest.fixture
def store(di: FlowsDi) -> ClientToolDispatchStore:
    return ClientToolDispatchStore(di.redis_client, ttl_seconds=60)


async def test_pending_list_is_scoped_to_user_and_company(
    di: FlowsDi, store: ClientToolDispatchStore, unique_id: str
) -> None:
    """Пользователь видит только свои волны своей компании, в порядке парковки, с текущим claim."""
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    mine_late = _record(f"t-late-{unique_id}", company_id=company_id, user_id=user_id, created_at="2026-01-02T00:00:00+00:00")
    mine_early = _record(f"t-early-{unique_id}", company_id=company_id, user_id=user_id)
    foreign_user = _record(f"t-u2-{unique_id}", company_id=company_id, user_id=f"user2-{unique_id}")
    foreign_company = _record(f"t-c2-{unique_id}", company_id=f"co2-{unique_id}", user_id=user_id)
    for record in (mine_late, mine_early, foreign_user, foreign_company):
        await store.mark_pending(record)
    assert await store.claim(mine_late.task_id, device_name=f"laptop-{unique_id}") is True

    pending = await di.client_tool_dispatch_service.list_pending(company_id=company_id, user_id=user_id)

    assert [(item.record.task_id, item.claimed_by) for item in pending.items] == [
        (mine_early.task_id, None),
        (mine_late.task_id, f"laptop-{unique_id}"),
    ]
    assert pending.items[0].record == mine_early
    for record in (mine_late, mine_early, foreign_user, foreign_company):
        await store.clear_pending(record.task_id)


async def test_claim_first_device_wins(
    di: FlowsDi, store: ClientToolDispatchStore, unique_id: str
) -> None:
    """Волну без устройства-исполнителя берёт первое устройство владельца, повторный claim не проходит."""
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    record = _record(f"t-claim-{unique_id}", company_id=company_id, user_id=user_id)
    await store.mark_pending(record)
    service = di.client_tool_dispatch_service

    first = await service.claim(company_id=company_id, user_id=user_id, task_id=record.task_id, device_name="macbook-a")
    second = await service.claim(company_id=company_id, user_id=user_id, task_id=record.task_id, device_name="macbook-b")
    again = await service.claim(company_id=company_id, user_id=user_id, task_id=record.task_id, device_name="macbook-a")

    assert (first, second, again) == (
        ClientToolClaimResponse(granted=True, claimed_by="macbook-a"),
        ClientToolClaimResponse(granted=False, claimed_by="macbook-a"),
        ClientToolClaimResponse(granted=False, claimed_by="macbook-a"),
    )
    await store.clear_pending(record.task_id)


async def test_wave_of_session_client_is_claimed_only_by_that_client(
    di: FlowsDi, store: ClientToolDispatchStore, unique_id: str
) -> None:
    """device_name волны закрепляет её за клиентом сессии: другое устройство владельца её не берёт."""
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    session_device = f"ide-{unique_id}"
    record = _record(f"t-pin-{unique_id}", company_id=company_id, user_id=user_id, device_name=session_device)
    await store.mark_pending(record)
    service = di.client_tool_dispatch_service

    other = await service.claim(company_id=company_id, user_id=user_id, task_id=record.task_id, device_name="macbook-b")
    own = await service.claim(company_id=company_id, user_id=user_id, task_id=record.task_id, device_name=session_device)

    assert (other, own) == (
        ClientToolClaimResponse(granted=False, claimed_by=None),
        ClientToolClaimResponse(granted=True, claimed_by=session_device),
    )
    await store.clear_pending(record.task_id)


async def test_release_only_by_claiming_device_then_wave_is_claimable_again(
    di: FlowsDi, store: ClientToolDispatchStore, unique_id: str
) -> None:
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    record = _record(f"t-release-{unique_id}", company_id=company_id, user_id=user_id)
    await store.mark_pending(record)
    service = di.client_tool_dispatch_service
    _ = await service.claim(company_id=company_id, user_id=user_id, task_id=record.task_id, device_name="macbook-a")

    intruder = await service.release(company_id=company_id, user_id=user_id, task_id=record.task_id, device_name="intruder")
    owner = await service.release(company_id=company_id, user_id=user_id, task_id=record.task_id, device_name="macbook-a")
    retry = await service.claim(company_id=company_id, user_id=user_id, task_id=record.task_id, device_name="macbook-b")

    assert (intruder, owner, retry) == (
        ClientToolReleaseResponse(released=False),
        ClientToolReleaseResponse(released=True),
        ClientToolClaimResponse(granted=True, claimed_by="macbook-b"),
    )
    await store.clear_pending(record.task_id)


@pytest.mark.parametrize("action", ["claim", "release"])
async def test_foreign_wave_is_not_found(
    di: FlowsDi, store: ClientToolDispatchStore, unique_id: str, action: str
) -> None:
    """Чужая волна неотличима от отсутствующей — и для другого пользователя, и для другой компании."""
    company_id = f"co-{unique_id}"
    record = _record(f"t-foreign-{unique_id}", company_id=company_id, user_id=f"owner-{unique_id}")
    await store.mark_pending(record)
    service = di.client_tool_dispatch_service
    intruders = [(company_id, f"intruder-{unique_id}"), (f"co2-{unique_id}", f"owner-{unique_id}")]

    for intruder_company_id, intruder_user_id in intruders:
        with pytest.raises(PlatformNotFoundError, match="Client tools task not found"):
            if action == "claim":
                _ = await service.claim(
                    company_id=intruder_company_id,
                    user_id=intruder_user_id,
                    task_id=record.task_id,
                    device_name="macbook-a",
                )
            else:
                _ = await service.release(
                    company_id=intruder_company_id,
                    user_id=intruder_user_id,
                    task_id=record.task_id,
                    device_name="macbook-a",
                )

    assert await store.claimed_device(record.task_id) is None
    await store.clear_pending(record.task_id)


async def test_expired_wave_disappears_from_pending(di: FlowsDi, unique_id: str) -> None:
    """Запись протухает по TTL: список пользователя её больше не отдаёт."""
    company_id = f"co-{unique_id}"
    user_id = f"user-{unique_id}"
    short_store = ClientToolDispatchStore(di.redis_client, ttl_seconds=1)
    await short_store.mark_pending(_record(f"t-ttl-{unique_id}", company_id=company_id, user_id=user_id))

    remaining = 1
    for _ in range(30):
        await asyncio.sleep(0.2)
        remaining = len(
            (await di.client_tool_dispatch_service.list_pending(company_id=company_id, user_id=user_id)).items
        )
        if remaining == 0:
            break

    assert remaining == 0


async def test_rest_claim_of_foreign_wave_is_404(
    client: AsyncClient, store: ClientToolDispatchStore, unique_id: str
) -> None:
    record = _record(f"t-rest-foreign-{unique_id}", company_id="system", user_id=f"owner-{unique_id}")
    await store.mark_pending(record)

    response = await client.post(_CLAIM_URL, json={"task_id": record.task_id, "device_name": "macbook-a"})

    assert response.status_code == 404, response.text
    assert parse_json_object(response.content, "claim.error")["error_code"] == "not_found"
    await store.clear_pending(record.task_id)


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
            (200, {"granted": False, "claimed_by": None}),
            (200, {"granted": True, "claimed_by": session_device}),
            (200, {"released": True}),
        ]

        canceled = await post_rpc(client, flow_id, CANCEL_TASK, {"id": task_id})
        assert "error" not in canceled, canceled
        after_cancel = await client.get(_PENDING_URL)
        assert _pending_for_context(parse_json_object(after_cancel.content, "pending"), context_id) == []
    finally:
        await delete_flow(client, flow_id)


async def test_refresh_claim_only_owner_extends(
    store: ClientToolDispatchStore, unique_id: str
) -> None:
    """Heartbeat владельца продлевает claim; чужой refresh отклоняется, потерянный claim не воскрешает."""
    record = _record(f"t-refresh-{unique_id}", company_id=f"co-{unique_id}", user_id=f"user-{unique_id}")
    await store.mark_pending(record)

    assert await store.refresh_claim(record.task_id, device_name="macbook-a") is False

    assert await store.claim(record.task_id, device_name="macbook-a") is True
    assert await store.refresh_claim(record.task_id, device_name="macbook-a") is True
    assert await store.refresh_claim(record.task_id, device_name="macbook-b") is False

    assert await store.release_claim(record.task_id, device_name="macbook-a") is True
    assert await store.refresh_claim(record.task_id, device_name="macbook-a") is False
    await store.clear_pending(record.task_id)


async def test_claim_expiry_allows_recovery_by_same_device(
    di: FlowsDi, unique_id: str
) -> None:
    """Истёкший claim не держит волну: устройство-владелец может взять её заново (crash recovery pump'а)."""
    short_store = ClientToolDispatchStore(di.redis_client, ttl_seconds=1)
    record = _record(
        f"t-expiry-{unique_id}", company_id=f"co-{unique_id}", user_id=f"user-{unique_id}", device_name="macbook-a"
    )
    await short_store.mark_pending(record)

    assert await short_store.claim(record.task_id, device_name="macbook-a", ttl_seconds=1) is True
    await asyncio.sleep(1.2)
    assert await short_store.claim(record.task_id, device_name="macbook-a") is True
    await short_store.clear_pending(record.task_id)
