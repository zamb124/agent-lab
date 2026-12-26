"""E2E: редактирование канала и модалка добавления участников."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.sync_e2e_helpers import (
    sync_e2e_click_platform_button,
    sync_e2e_create_topic_channel_and_open,
    sync_e2e_open,
    sync_sidebar_channel_nav,
)
from tests.ui.harness import AppUI, ui_form_submit


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_user_edits_channel_after_resize_and_opens_members_add(
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    await sync_e2e_open(sync_ui, ui_page_system)

    await sync_e2e_create_topic_channel_and_open(
        ui_page_system,
        unique_id,
        channel_prefix="Канал правок",
    )
    first_name = f"Канал после правки {unique_id}"
    second_name = f"Новый канал {unique_id}"

    header = ui_page_system.locator("sync-chat-header")
    settings_btn = header.locator('button[title="Настройки"]').or_(header.locator('button[title="Settings"]'))
    await settings_btn.first.click()
    edit = ui_page_system.locator("sync-channel-edit-modal")
    await expect(edit).to_be_visible()
    await edit.locator("input.field-pill-input").first.fill(first_name)
    await ui_page_system.set_viewport_size({"width": 390, "height": 844})
    await expect(ui_form_submit(edit)).to_have_count(1)
    await expect(edit.locator("input.field-pill-input").first).to_have_value(first_name)
    await ui_page_system.set_viewport_size({"width": 1280, "height": 900})
    await ui_form_submit(edit).click()
    await expect(edit).to_be_hidden(timeout=30_000)
    await expect(sync_sidebar_channel_nav(ui_page_system, first_name)).to_be_visible(timeout=30_000)

    await sync_sidebar_channel_nav(ui_page_system, first_name).click()
    await settings_btn.first.click()
    edit = ui_page_system.locator("sync-channel-edit-modal")
    await expect(edit).to_be_visible()
    await edit.locator("input.field-pill-input").first.fill(second_name)
    await sync_e2e_click_platform_button(edit.locator(".form-footer"), "Сохранить", "Save")
    await expect(edit).to_be_hidden(timeout=30_000)
    await expect(sync_sidebar_channel_nav(ui_page_system, second_name)).to_be_visible(timeout=30_000)

    await sync_sidebar_channel_nav(ui_page_system, second_name).click()
    await settings_btn.first.click()
    edit = ui_page_system.locator("sync-channel-edit-modal")
    await expect(edit).to_be_visible()
    await edit.locator("button.add-members-icon-btn").click()
    members = ui_page_system.locator("sync-channel-members-add-modal")
    await expect(members).to_be_visible()
    members_title = members.get_by_role("heading", name="Добавить участников").or_(
        members.get_by_role("heading", name="Add members")
    )
    await expect(members_title).to_be_visible()
