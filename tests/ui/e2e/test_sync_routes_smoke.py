"""E2E: настройки рабочего пространства и запланированные звонки Sync."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.sync_e2e_helpers import sync_e2e_open_sync_defaults
from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_sync_settings_route_renders(
    sync_ui: AppUI,
    ui_page_system: Page,
) -> None:
    await sync_ui.open(ui_page_system)
    await sync_ui.expect_shell(ui_page_system)
    modal = await sync_e2e_open_sync_defaults(ui_page_system)
    await expect(modal.locator(".modal-title")).to_have_text(
        re.compile(r"Sync-настройки пространства|Namespace sync settings"),
    )
    await expect(modal.get_by_role("switch")).to_have_count(2)
    await ui_page_system.keyboard.press("Escape")
    await expect(modal).to_be_hidden()
    await expect(ui_page_system.locator("sync-chat-list")).to_be_visible()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_sync_calls_scheduled_route_renders(
    sync_ui: AppUI,
    ui_page_system: Page,
) -> None:
    await sync_ui.open(ui_page_system)
    await sync_ui.expect_shell(ui_page_system)
    await ui_page_system.goto(f"{sync_ui.origin}/sync/calls/scheduled", wait_until="domcontentloaded")
    await sync_ui.expect_shell(ui_page_system)
    await expect(ui_page_system.locator("platform-calendar[meetings-only] .calendar-main")).to_have_attribute(
        "aria-label",
        re.compile(r"Scheduled meetings|Запланированные встречи"),
        timeout=30_000,
    )
    create_meeting = ui_page_system.get_by_role("button", name="Новая встреча").or_(
        ui_page_system.get_by_role("button", name="New meeting")
    )
    await expect(create_meeting).to_be_visible()
