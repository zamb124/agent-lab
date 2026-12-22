"""Авторизованный путь мобильного пользователя до приватного события без установки и отправки."""

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from tests.realtime.calendar_notifications import calendar_run
from tests.ui.e2e.company_scenario import PRIMARY, member


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.usefixtures("worktracker_http_service", "sync_service")
@pytest.mark.real_taskiq
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.timeout(120)
async def test_calendar_member(
    frontend_di: FrontendDi, frontend_client: AsyncClient, realtime_client_http: AsyncClient,
    unique_id: str, auth_token_system_user2: str, auth_token_company2_user2: str,
) -> None:
    async with (
        member(frontend_di, unique_id, PRIMARY) as token,
        calendar_run(
            frontend_di, frontend_client, realtime_client_http, token,
            (auth_token_system_user2, auth_token_company2_user2),
        ) as run,
    ):
        await run.check_lifecycle()
