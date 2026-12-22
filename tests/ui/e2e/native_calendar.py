"""Calendar → Sync → Realtime → provider → signed-in Linnex. No product overrides."""

import asyncio
import os
from pathlib import Path

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from core.config import get_settings
from core.push.channels import get_push_channels
from tests.realtime.calendar_notifications import calendar_run
from tests.ui.e2e.android_webview import AndroidDevice
from tests.ui.e2e.company_scenario import (
    PRIMARY,
    CompanyTraffic,
    chat,
    member,
    registered_device,
    verify_registered_timer,
)
from tests.ui.e2e.flows_e2e_helpers import flows_doc_flow_id
from tests.ui.e2e.ios_webview import IOSDevice, timer_label
from tests.ui.e2e.mobile_session import (
    SECOND_ORIGIN,
    SHELL_ORIGIN,
    gateway,
    native_device,
    native_flow,
    open_session,
)
from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.usefixtures("worktracker_http_service", "sync_service", "_ui_secondary_resources")
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.real_taskiq
@pytest.mark.timeout(360)
async def test_calendar_on_device(
    flows_ui: AppUI, frontend_ui: AppUI, unique_id: str, tmp_path: Path, frontend_di: FrontendDi,
    frontend_client: AsyncClient, realtime_client_http: AsyncClient,
    auth_token_system_user2: str, auth_token_company2_user2: str,
) -> None:
    directory = Path(os.environ["LINNEX_SIM_DIR"])
    device = native_device(directory, "linnex", SECOND_ORIGIN, SHELL_ORIGIN)
    assert isinstance(device, (IOSDevice, AndroidDevice))
    assert get_settings().push.apns_use_sandbox and not os.environ.get("PUSH_TEST_FCM_FILE")
    assert os.environ["LINNEX_SIM_PUSH"] == ("fcm" if isinstance(device, AndroidDevice) else "apns")
    assert os.environ.get("LINNEX_SIM_OPEN_TIMER") != "1" and os.environ.get("LINNEX_SIM_ISLAND") != "1"
    flow_id = flows_doc_flow_id("native", unique_id)
    traffic = CompanyTraffic(product="linnex")
    out = Path(os.environ.get("LINNEX_PUSH_EVIDENCE", str(tmp_path))) / "calendar.png"
    async with (
        member(frontend_di, unique_id, PRIMARY) as token,
        gateway(directory, frontend_ui, flows_ui, flow_id, traffic) as (_, origin),
        native_flow(device, origin, flow_id, token, tmp_path / "unused.docx"),
    ):
        _, view = await open_session(device, flow_id, token, entry=SHELL_ORIGIN)
        try:
            first = await chat(view)
            assert first["companyId"] == PRIMARY
            subscription = await registered_device(device, view, str(first["userId"]))
            assert get_push_channels().channel_for(subscription) is not None
            async with calendar_run(
                frontend_di, frontend_client, realtime_client_http, token,
                (auth_token_system_user2, auth_token_company2_user2), subscription,
            ) as run:
                if isinstance(device, AndroidDevice):
                    message = await device.rich_banner(out, run.start, mode="interrupt", timer=True)
                else:
                    # Observe SpringBoard immediately. An HTTP receipt can arrive after the banner disappears.
                    async with asyncio.TaskGroup() as tasks:
                        async with device.banner(out, traffic.begin_launch, tap=False, timer=True):
                            dispatch = tasks.create_task(run.start())
                    message = dispatch.result()
                    await verify_registered_timer(view, subscription, traffic, message.timer_thread())
                assert message.timer_thread()

                async def change(end: bool) -> tuple[str, int]:
                    update = await run.change(end)
                    assert update.timer_thread() == message.timer_thread()
                    return update.event_id, update.timer_version()

                if isinstance(device, AndroidDevice):
                    await device.verify_timer(message.event_id, out, remote=change)
                else:
                    since = len(traffic.requests)
                    await device.verify_timer(out, remote=change, expected=await timer_label(view.evaluate, run.deadline))
                    await verify_registered_timer(view, subscription, traffic, None, since=since)
                assert len(run.events) == 3 and run.deleted
                assert not traffic.switches and not traffic.sends
        finally:
            await view.close()
