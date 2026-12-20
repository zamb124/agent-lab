"""Real Chromium call without granting audio or camera permission."""

from contextlib import asynccontextmanager

from playwright.async_api import Page, async_playwright, expect

from tests.ui.browser_auth import add_auth_token_cookie
from tests.ui.centrifugo_ws_proxy import ensure_centrifugo_ws_proxy
from tests.ui.e2e.sync_e2e_helpers import (
    sync_api_add_channel_member,
    sync_api_channel_id_by_name,
    sync_e2e_create_topic_channel_and_open,
    sync_e2e_open_with_namespace,
)
from tests.ui.e2e_worker import ui_e2e_scope_headers


@asynccontextmanager
async def employee_call(
    sync_ui, ui_user_system, ui_user_system_member, unique_id, tmp_path, employees
):
    await ensure_centrifugo_ws_proxy()
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, channel="chromium")
        try:

            async def open_client(token: str, role: str) -> Page:
                context = await browser.new_context(
                    permissions=[],
                    locale="ru-RU",
                    extra_http_headers=ui_e2e_scope_headers(),
                    record_video_dir=tmp_path / role,
                )
                await add_auth_token_cookie(context, token)
                client = await context.new_page()
                await sync_e2e_open_with_namespace(sync_ui, client, unique_id)
                return client

            page = await open_client(ui_user_system.token, "host")
            channel = await sync_e2e_create_topic_channel_and_open(page, unique_id)
            channel_id = await sync_api_channel_id_by_name(
                sync_ui.origin, ui_user_system.token, channel
            )
            await sync_api_add_channel_member(
                sync_ui.origin, ui_user_system.token, channel_id, ui_user_system_member.user_id
            )
            await page.locator(
                'sync-chat-header button:has(platform-icon[name="video"])'
            ).first.click()
            overlay = page.locator("sync-call-overlay-modal")
            picker = overlay.locator(".employee-picker")
            await expect(picker).to_be_visible(timeout=60_000)
            await page.set_viewport_size({"width": 320, "height": 568})
            await picker.click()
            rows = [
                overlay.locator(f'.employee-row:has(platform-user-chip[user-id="{uid}"])')
                for uid in employees
            ]
            # Invite both without waiting for the first admission to finish.
            for row in rows:
                await row.locator("platform-button").get_by_role("button").click(timeout=20_000)
            for row in rows:
                await expect(row.locator('platform-icon[name="check"]')).to_be_visible(
                    timeout=20_000
                )
            await picker.click()
            yield page, overlay, channel, open_client
        finally:
            for context in browser.contexts:
                await context.close()
            await browser.close()
