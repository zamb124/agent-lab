"""Clients for platform owners and anonymous search sessions."""

from collections.abc import Iterator

import pytest
import pytest_asyncio
from httpx2 import ASGITransport, AsyncClient

from tests.fixtures.clients import asgi_client
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.payments import AcquiringTerminal, require_configured_provider


@pytest_asyncio.fixture
async def frontend_client_system(frontend_app, auth_token_system):
    async with AsyncClient(
        transport=ASGITransport(app=frontend_app),
        base_url="http://testserver",
        cookies={"auth_token": auth_token_system},
        follow_redirects=True,
    ) as client:
        yield client


@pytest_asyncio.fixture
async def public_search_client(frontend_app, unique_id):
    """Анонимный клиент с уникальным client IP — свой redis-ключ квоты."""
    async with asgi_client(
        frontend_app, peer_id=unique_id, origin="http://testserver", follow_redirects=True,
    ) as client:
        yield client


@pytest.fixture
def bank_http(emulator_server: EmulatorServer) -> Iterator[AcquiringTerminal]:
    terminal = AcquiringTerminal(require_configured_provider())
    config = terminal.provider.config
    original_url = config.api_url
    with emulator_server.serve(terminal.app, strip_prefix=True) as url:
        try:
            config.api_url = url
            yield terminal
        finally:
            config.api_url = original_url
    if terminal.errors:
        raise ExceptionGroup("Invalid acquiring requests", terminal.errors)
