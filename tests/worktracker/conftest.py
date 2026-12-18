"""
Worktracker-специфичные фикстуры.

HTTP: worktracker_client (ASGI), worktracker_client_http (session HTTP).
Service: worktracker_di, worktracker_service.
Helpers: worktracker_queue, worktracker_board.
Realtime: platform_events_listener (шина Redis platform:events).
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient

from apps.worktracker.di import WorktrackerDi
from core.worktracker.models import (
    Board,
    BoardColumn,
    UserActor,
    WorkItemState,
    WorkQueue,
)
from core.worktracker.service import WorkItemService
from tests.fixtures.platform_events import (
    PlatformEventsReceive,
)
from tests.fixtures.platform_events import (
    platform_events_listener as open_platform_events_stream,
)

API_PREFIX = "/worktracker/api/v1"

UiEventsReceive = PlatformEventsReceive


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--worktracker-http-load", action="store_true",
        help="Запустить полный профиль личного списка с 100 000 задач на тестовом стенде.",
    )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Все сценарии Worktracker используют реальные сервисы и воркеры."""
    for item in items:
        if item.nodeid.startswith("tests/worktracker/"):
            item.add_marker(pytest.mark.no_test_doubles)
            item.add_marker(pytest.mark.no_service_client_patch)


@pytest.fixture
def worktracker_service(worktracker_di: WorktrackerDi) -> WorkItemService:
    return worktracker_di.work_item_service


@pytest_asyncio.fixture
async def worktracker_client_company2(
    worktracker_app: FastAPI, auth_headers_company2: dict[str, str],
) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=worktracker_app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers=auth_headers_company2,
    ) as client:
        yield client


@pytest_asyncio.fixture
async def worktracker_queue(
    worktracker_service: WorkItemService, unique_id: str, system_user_id: str
) -> WorkQueue:
    return await worktracker_service.create_queue(
        company_id="system",
        name=f"Queue {unique_id}",
        slug=f"q-{unique_id}",
        creator=UserActor(user_id=system_user_id),
    )


@pytest_asyncio.fixture
async def worktracker_board(worktracker_service: WorkItemService, unique_id: str) -> Board:
    return await worktracker_service.create_board(
        company_id="system",
        name=f"Board {unique_id}",
        columns=[
            BoardColumn(
                board_column_id="todo",
                label="To do",
                state=WorkItemState.OPEN,
                position=0,
            ),
            BoardColumn(
                board_column_id="done",
                label="Done",
                state=WorkItemState.DONE,
                position=1,
            ),
        ],
    )


@pytest_asyncio.fixture()
async def platform_events_listener() -> AsyncIterator[UiEventsReceive]:
    async with open_platform_events_stream() as receive:
        yield receive
