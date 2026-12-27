"""Explicit real speech lane. Browser host and a second participant with an SDK mic."""

import json
import re

import pytest
from playwright.async_api import expect

from core.identity.employee_turn import EMPLOYEE_CALL_PREFIX, employee_admission_key
from core.test_scope import sync_session_test_scope
from core.worktracker.models import WorkItem
from tests.sync.api._realtime_helpers import http_owner
from tests.sync.employee_helpers import CREATE, assert_created, create_task_script, employee_flow
from tests.sync.employee_rtc import (
    command,
    connected,
    microphone,
    real_speech_models,
    speech,
    wait_phase,
)
from tests.ui.e2e.sync_employee_call import employee_call


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.no_test_doubles(allow_mock_llm=True)
@pytest.mark.timeout(360, func_only=True)
@pytest.mark.usefixtures(
    "local_livekit", "flows_service", "worktracker_di", "worktracker_http_service", "live_speech_ready"
)
async def test_employee_worktracker_receipt_before_audio(
    sync_ui,
    ui_user_system,
    ui_user_system_member,
    di,
    unique_id,
    tmp_path, no_media_browser,
    mock_llm_redis,
):
    company, owner = ui_user_system.company_id, ui_user_system.user_id
    speaker = ui_user_system_member.user_id
    flow = f"mobile_{unique_id}"
    async with (
        real_speech_models(company),
        employee_flow(company, flow, owner, di, tools=[CREATE], name="Алиса") as uid,
        employee_flow(company, f"observer_{unique_id}", owner, di, name="Максим") as observer,
        employee_call(
            sync_ui, ui_user_system, ui_user_system_member, unique_id, tmp_path, (uid, observer),
            browser=no_media_browser,
        ) as call,
        http_owner(ui_user_system_member.token) as http,
    ):
        page, overlay, _, _ = call
        call_id = await overlay.evaluate("el => el.callId")
        admission = await di.redis_client.get(employee_admission_key(company, call_id, uid))
        assert admission
        await sync_session_test_scope(
            di.redis_client, f"{flow}:{EMPLOYEE_CALL_PREFIX}{call_id}:{admission}"
        )
        await mock_llm_redis(
            create_task_script(
                speaker, confirmation="Задача создана. Проверьте каталог перед встречей."
            )
        )
        existing = frozenset(item.work_item_id for item in await WorkItem.list_created_desc(company))
        async with connected(http, call_id, accept=True) as member, microphone(member) as mic:
            await wait_phase(member, uid, "idle")
            assert await command(member, uid, "start") == "ok"
            await wait_phase(member, uid, "listening", speaker)
            tile = overlay.locator(f'[data-tile-key="{uid}"]')
            stop = tile.locator('.employee-actions button:has(platform-icon[name="stop"])')
            await expect(stop).to_be_visible()
            prior = await stop.bounding_box()
            await mic.say(speech("create_task.wav"))
            assert await command(member, uid, "send") == "ok"
            await wait_phase(member, uid, "synthesizing", speaker, timeout=170)
            receipt = tile.locator(".employee-receipt")
            await expect(receipt).to_have_text(re.compile(r"(Создано задач|Tasks created) · 1"))
            await expect(overlay.locator(".employee-receipt")).to_have_count(1)
            await expect(tile.get_by_role("status")).to_have_accessible_name(
                re.compile("Готовлю аудио|Preparing audio")
            )
            assert json.loads(member.remote_participants[uid].metadata)["phase"] == "synthesizing"
            item_id = await assert_created(company, uid, speaker, existing=existing)
            assert item_id not in await tile.inner_text()
            await page.screenshot(path=tmp_path / "receipt-synthesizing.png")
            assert prior and await stop.bounding_box() == prior
            await stop.click()
            await wait_phase(member, uid, "undelivered")
            await expect(tile.locator(".employee-ask")).to_be_visible()
            await page.emulate_media(reduced_motion="reduce")
            for width, height in ((320, 568), (844, 390), (1440, 900)):
                await page.set_viewport_size({"width": width, "height": height})
                await expect(receipt).to_be_visible()
                await tile.locator(".employee-ask").click(trial=True)
                assert await receipt.evaluate("""el => {
                    const r = el.getBoundingClientRect();
                    return el.scrollWidth <= el.clientWidth && [0.1,0.5,0.9].every(x =>
                        el.contains(el.getRootNode().elementFromPoint(r.x + x*r.width,r.y + r.height/2)));
                }""")
                await page.screenshot(path=tmp_path / f"receipt-{width}.png")
            assert await command(member, uid, "start") == "ok"
            # The start RPC can complete before LiveKit replaces the previous undelivered metadata.
            await wait_phase(member, uid, "listening", speaker, from_undelivered=True)
            await expect(receipt).to_have_count(0)
            assert await command(member, uid, "stop") == "ok"
            await wait_phase(member, uid, "idle")
            assert await assert_created(company, uid, speaker, existing=existing) == item_id
