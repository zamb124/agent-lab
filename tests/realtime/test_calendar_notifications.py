"""Real calendar API, Sync, reminder dispatch, Centrifugo and stored private envelopes."""

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from tests.realtime.calendar_notifications import KIND, calendar_run
from tests.realtime.centrifugo_ws import assert_no_platform_event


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
        frontend_di, frontend_client, realtime_client_http, auth_token_company2, auth_token_company2_user2,
    ) as run:
        start = await run.start()
        update = await run.change(False)
        end = await run.change(True)
        assert start.timer_thread() and start.timer_thread() == update.timer_thread() == end.timer_thread()
        assert len(run.events) == 3
        await assert_no_platform_event(run.socket, type_=KIND)
