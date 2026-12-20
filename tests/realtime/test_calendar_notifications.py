"""Real calendar API, Sync, reminder dispatch, Centrifugo and stored private envelopes."""

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from tests.realtime.calendar_notifications import calendar_run


@pytest.mark.asyncio
@pytest.mark.usefixtures("sync_service")
@pytest.mark.real_taskiq
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.timeout(120)
async def test_calendar_notification_lifecycle(
    frontend_di: FrontendDi, frontend_client: AsyncClient, realtime_client_http: AsyncClient,
    auth_token_company2: str, auth_token_company2_user2: str,
) -> None:
    async with calendar_run(
        frontend_di, frontend_client, realtime_client_http, auth_token_company2, (auth_token_company2_user2,),
    ) as run:
        await run.check_lifecycle()
