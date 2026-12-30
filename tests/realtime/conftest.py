"""Realtime E2E: живой Centrifugo :19000 + Granian bus :9025, без ASGI-патча."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack

import pytest
import pytest_asyncio

from apps.frontend.di import FrontendDi
from apps.realtime.services.bus_service import RealtimeBusService
from apps.realtime.services.command_dispatcher import CommandDispatcher
from core.authz.service import AuthzService
from core.config import get_settings
from tests.fixtures.auth import Principal, seed_principal
from tests.fixtures.clients import ServiceClients
from tests.realtime.contracts import CommandSession


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    no_doubles = pytest.mark.no_test_doubles
    no_asgi = pytest.mark.no_service_client_patch
    timeout_20 = pytest.mark.timeout(20)
    positions = [i for i, item in enumerate(items) if item.nodeid.startswith("tests/realtime/")]
    commands = [items[i] for i in positions]
    # WS and REST run consecutively on one worker and share one guest reservation.
    for item in commands:
        if (
            isinstance(item, pytest.Function) and hasattr(item, "callspec")
            and item.callspec.params.get("canonical_type") == "flows/code/execute_requested"
        ):
            item.add_marker(pytest.mark.sandbox_vm)
    commands.sort(key=lambda item: item.get_closest_marker("sandbox_vm") is None)
    for position, item in zip(positions, commands, strict=True):
        items[position] = item
        item.add_marker(no_doubles)
        item.add_marker(no_asgi)
        if item.get_closest_marker("timeout") is None:
            item.add_marker(timeout_20)


@pytest_asyncio.fixture
async def command_cleanup() -> AsyncIterator[AsyncExitStack]:
    async with AsyncExitStack() as stack:
        yield stack


@pytest.fixture
def realtime_event_log(realtime_service: None, authz_service: AuthzService) -> RealtimeBusService:
    """Строки лога пишет pytest в ту же БД, которую читает sweeper процесса granian."""
    _ = realtime_service
    realtime = get_settings().realtime
    return RealtimeBusService(realtime, CommandDispatcher(realtime), authz_service)


@pytest_asyncio.fixture(scope="session")
async def system_commands(
    realtime_service: None, auth_token_system: str, service_clients: ServiceClients,
) -> AsyncIterator[CommandSession]:
    _ = realtime_service
    async with CommandSession.shared(Principal(auth_token_system), service_clients) as commands:
        yield commands


# Each unfiltered collection must remain stable across its two reads.
_PRIVATE_COMPANY = frozenset(
    {
        "search/providers/list_requested",
        "search/providers/update_requested",
        "search/providers/reset_requested",
        "search/providers/order_update_requested",
        "office/company_members/list_requested",
        "networkle/access_requests/list_requested",
        "networkle/entities/aggregate_requested",
        "networkle/entities/export_requested",
        "networkle/memory/catalog_requested",
        "flows/evaluation/run_jobs_enqueue_pending_requested",
        "flows/mcp_servers/list_requested",
        "flows/nodes_catalog/list_requested",
        "flows/resources/list_requested",
        "flows/tools/list_requested",
        "flows/agent_skills/list_requested",
    }
)


@pytest_asyncio.fixture
async def command_session(
    canonical_type: str,
    unique_id: str,
    frontend_di: FrontendDi,
    system_commands: CommandSession,
) -> CommandSession:
    if canonical_type not in _PRIVATE_COMPANY:
        return system_commands
    owner = await seed_principal(frontend_di, unique_id=unique_id)
    return CommandSession(owner, system_commands.clients)
