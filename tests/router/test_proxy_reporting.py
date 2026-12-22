"""Connection evidence must belong to the operation that established the connection."""

import asyncio
import json
from decimal import Decimal
from functools import partial

import httpx2
import pytest

from core.ai.router_control import RouterControl
from core.billing.router import RouterBinding
from core.models.billing_resource_price import BillingResourcePrice
from core.models.router_operation import RouterOperation
from tests.fixtures.router_billing import admission
from tests.router.client import Router


@pytest.mark.parametrize(("unavailable_first", "overlap"), [(False, False), (True, False), (False, True)])
async def test_proxy_reuse_and_connection_evidence(
    router_url: Router, approved_proxy_routes: dict[str, list[str]], unavailable_first: bool, overlap: bool,
    refused_proxy: str,
) -> None:
    url, sends, receipts = router_url
    selected_routes: list[int] = []
    connected = 0
    received = asyncio.Event()
    release = asyncio.Event()

    async def proxy(index: int, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal connected
        connected += 1
        try:
            while request_line := await reader.readline():
                assert request_line.startswith(b"POST http://127.0.0.1:")
                selected_routes.append(index)
                headers = await reader.readuntil(b"\r\n\r\n")
                length = next(int(line.split(b":")[1]) for line in headers.lower().splitlines()
                              if line.startswith(b"content-length:"))
                _ = await reader.readexactly(length)
                if overlap and len(selected_routes) == 1:
                    received.set()
                    _ = await release.wait()
                answer = json.dumps({"choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                                                 "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
                writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(answer)}\r\n\r\n".encode())
                writer.write(answer)
                await writer.drain()
                if len(selected_routes) >= 3:
                    break
        finally:
            writer.close()
            await writer.wait_closed()

    async with (
        await asyncio.start_server(partial(proxy, 0), "127.0.0.1", 0) as first,
        await asyncio.start_server(partial(proxy, 1), "127.0.0.1", 0) as second,
    ):
        routes = [f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}" for server in (first, second)]
        approved_proxy_routes["Bearer measured"] = routes
        if unavailable_first:
            routes.insert(0, refused_proxy)
        try:
            async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
                async def invoke(key: str, status: int) -> str:
                    response = await client.post(
                        "chat/completions",
                        headers={"authorization": f"Bearer {key}"},
                        json={"model": "test/chat", "messages": [{"role": "user", "content": "ok"}]},
                    )
                    assert response.status_code == status
                    if status == 503:
                        assert "egress_unavailable" in response.text and "127.0.0.1" not in response.text
                    operation = response.headers["x-request-id"]
                    assert sum(item["operation_id"] == operation for item in receipts) == 1
                    return operation

                if unavailable_first:
                    _ = await invoke("measured", 503)
                    assert receipts[0]["proxy_connect_failed"] is True
                    assert not selected_routes and not sends
                if overlap:
                    async with asyncio.timeout(15), asyncio.TaskGroup() as group:
                        pending = group.create_task(invoke("measured", 200))
                        _ = await received.wait()
                        personal, managed = await asyncio.gather(invoke("personal", 200), invoke("managed", 200))
                        assert not pending.done()
                        assert {str(item["operation_id"]) for item in receipts} == {personal, managed}
                        assert all("proxy_connect_us" not in item for item in receipts)
                        release.set()
                    assert receipts[-1]["operation_id"] == pending.result()
                else:
                    _ = await invoke("measured", 200)
                assert selected_routes == [0]
                if unavailable_first:
                    # A configuration refresh can withdraw the failed address.
                    _ = routes.pop(0)
                _ = await invoke("measured", 200)
                _ = await invoke("measured", 200)
                _ = await invoke("personal", 200)
        finally:
            release.set()
            first.close_clients()
            second.close_clients()
    assert connected == 2 and len(selected_routes) == 3 and selected_routes[:2] == [0, 1]
    expected = ["Bearer client-key"]
    if overlap:
        expected.extend(["Bearer provider-key", "Bearer client-key"])
    assert sorted(sends) == sorted(expected)
    assert len(receipts) == len(expected) + 3 + int(unavailable_first)
    times = [receipt["proxy_connect_us"] for receipt in receipts[-4:-2]]
    assert all(isinstance(value, int) and value > 0 for value in times)
    left, right = times
    assert isinstance(left, int) and isinstance(right, int)
    assert selected_routes[2] == int(right < left)
    assert all("proxy_connect_us" not in receipt for receipt in receipts[-2:])
    assert all("127.0.0.1" not in str(receipt) for receipt in receipts)


async def test_proxy_tls_handshake_timeout(
    router_url: Router, approved_proxy_routes: dict[str, list[str]],
    system_user_id: str, billing_bindings: dict[str, RouterBinding], control: RouterControl,
) -> None:
    """An established TCP socket is not evidence that the TLS proxy is usable."""
    url, sends, receipts = router_url
    binding = await admission(system_user_id, balance=1)
    billing_bindings["Bearer stalled"] = binding.model_copy(update={"maximum_usd": None, "maximum_token_rub": Decimal(1)})
    await BillingResourcePrice.replace_catalog(binding.company_id, {"llm": {"*": 0.1}})
    connections = 0

    async def stall(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal connections
        connections += 1
        try:
            _ = await reader.read()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(stall, "127.0.0.1", 0) as server:
        approved_proxy_routes["Bearer stalled"] = [f"https://127.0.0.1:{server.sockets[0].getsockname()[1]}"]
        # The client deadline must include Router's 5 s connect budget and the signed-off outcome.
        async with httpx2.AsyncClient(base_url=url, trust_env=False, timeout=15) as client:
            result = await client.post(
                "chat/completions", headers={"authorization": "Bearer stalled"},
                json={"model": "test/chat", "messages": [{"role": "user", "content": "ok"}]},
            )
        server.close_clients()
    assert result.status_code == 503 and "egress_unavailable" in result.text
    assert not sends and connections == len(receipts) == 1
    assert receipts[0]["operation_id"] == result.headers["x-request-id"]
    assert receipts[0]["proxy_connect_failed"] is True and "proxy_connect_us" not in receipts[0]
    operation = await RouterOperation.get(result.headers["x-request-id"])
    assert operation and operation.state == "rejected" and operation.reservation_id
    assert operation.held_rub == 0 and operation.charged_rub is None and operation.usage_id is None
    company, available, held = await control.billing.subscription_funds(binding.company_id)
    assert company.balance == available == 1 and held == 0
