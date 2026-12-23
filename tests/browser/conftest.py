"""Share the stack CDP server. Only direct adapter tests need in-process DI."""

from collections.abc import AsyncIterator

import pytest
from httpx2 import AsyncClient

from apps.browser.di import BrowserDi
from apps.browser.services.runtime_facade import BrowserRuntimeFacade
from tests.fixtures.clients import ServiceClients
from tests.fixtures.service_processes import ServiceProcesses


@pytest.fixture(scope="session")
async def browser_runtime(service_processes: ServiceProcesses) -> BrowserRuntimeFacade:
    return (await service_processes.di(BrowserDi)).browser_runtime


@pytest.fixture
async def browser_client_http(
    service_clients: ServiceClients, auth_headers_system: dict[str, str],
) -> AsyncIterator[AsyncClient]:
    async with service_clients.open("browser", auth_headers_system) as client:
        yield client
