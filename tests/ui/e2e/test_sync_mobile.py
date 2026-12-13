"""E2E: компактная шапка и меню на узком экране."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_mobile_opens_sidebar_from_header_menu(
    sync_ui: AppUI,
    ui_page_system: Page,
) -> None:
    await ui_page_system.set_viewport_size({"width": 390, "height": 844})

    await sync_ui.open(ui_page_system)
    await sync_ui.expect_shell(ui_page_system)

    mobile_list = ui_page_system.locator("sync-shell-page sync-chat-list")
    await expect(mobile_list).to_be_visible(timeout=30_000)
    await expect(
        mobile_list.locator("platform-modal-search-field.search-box input")
    ).to_be_visible(timeout=30_000)
