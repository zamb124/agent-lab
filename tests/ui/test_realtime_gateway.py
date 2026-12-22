"""Two independent authenticated sessions through the browser's actual WS listener."""

import pytest

from tests.realtime.centrifugo_ws import connect_centrifugo


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.real_taskiq
@pytest.mark.usefixtures("realtime_service")
async def test_browser_reconnect(auth_token_system: str, ui_gateway: str) -> None:
    clients: set[str] = set()
    for _ in range(2):
        async with connect_centrifugo(auth_token_system, url=ui_gateway) as client:
            assert client.client_id and client.client_id not in clients
            clients.add(client.client_id)
