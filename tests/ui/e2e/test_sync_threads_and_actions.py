"""E2E: треды и действия с сообщением (ответ, реакция, редактирование, удаление)."""

from __future__ import annotations

import asyncio
import re

import pytest
from playwright.async_api import Locator, Page, expect

from tests.ui.e2e.sync_e2e_helpers import (
    sync_api_channel_id_by_name,
    sync_api_find_message_id_with_text,
    sync_api_react_to_message,
    sync_e2e_create_topic_channel_and_open,
    sync_e2e_dismiss_pwa_install_banner,
    sync_e2e_expect_ws_open,
    sync_sidebar_channel_nav,
)
from tests.ui.harness import AppUI


async def _open_message_context_menu(page: Page, bubble: Locator) -> None:
    _ = await page.wait_for_function(
        """() => {
            const bus = window.__PLATFORM_BUS__;
            if (!bus || typeof bus.getState !== 'function') return false;
            const user = bus.getState().auth && bus.getState().auth.user;
            return !!(user && typeof user.user_id === 'string' && user.user_id.length > 0);
        }""",
        timeout=15_000,
    )
    # data-own появляется после сверки sender с auth — без него Delete/Edit скрыты.
    await expect(bubble).to_have_attribute("data-own", "", timeout=15_000)
    menu = page.locator("sync-message-context-menu platform-popover[open]")
    for _attempt in range(3):
        await bubble.click(button="right")
        try:
            await expect(menu).to_be_visible(timeout=5_000)
            # Своё сообщение: Delete обязан быть (канал/message резолвятся из target).
            delete_item = menu.locator(".item").filter(
                has_text=re.compile(r"Удалить|Delete")
            ).first
            await expect(delete_item).to_be_visible(timeout=3_000)
            return
        except AssertionError:
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.2)
    await expect(menu).to_be_visible(timeout=5_000)
    await expect(
        menu.locator(".item").filter(has_text=re.compile(r"Удалить|Delete")).first
    ).to_be_visible(timeout=5_000)


async def _click_context_item(page: Page, *labels: str) -> None:
    pattern = re.compile("|".join(re.escape(label) for label in labels))
    item = page.locator("sync-message-context-menu platform-popover[open]").locator(".item").filter(
        has_text=pattern
    ).first
    await expect(item).to_be_visible(timeout=10_000)
    await item.click()


async def _seed_topic_channel(
    sync_ui: AppUI,
    page: Page,
    unique_id: str,
) -> None:
    await sync_ui.open(page)
    await sync_ui.expect_shell(page)
    await sync_e2e_dismiss_pwa_install_banner(page)
    await sync_e2e_expect_ws_open(page)
    await expect(page.locator("sync-chat-list")).to_be_visible(timeout=30_000)
    await expect(
        page.locator("sync-chat-list platform-sidebar-namespace-select")
    ).to_have_count(0)
    _ = await sync_e2e_create_topic_channel_and_open(
        page,
        unique_id,
        channel_prefix="Канал тредов",
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_user_reply_opens_thread_in_drawer(
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    root_text = f"Корень треда {unique_id}"
    reply_text = f"Ответ в треде {unique_id}"

    await _seed_topic_channel(sync_ui, ui_page_system, unique_id)
    composer = ui_page_system.locator("sync-message-composer")
    await composer.locator('textarea[data-canon="composer"]').fill(root_text)
    await composer.locator('button.send').click()
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(root_text, exact=True)
    ).to_be_visible(timeout=30_000)
    bubble = ui_page_system.locator("sync-message-bubble").filter(has_text=root_text)
    await _open_message_context_menu(ui_page_system, bubble)
    await _click_context_item(ui_page_system, "Открыть тред", "Open thread")
    thread_drawer = ui_page_system.locator("sync-thread-drawer")
    await expect(thread_drawer).to_have_attribute("open", "", timeout=15_000)
    thread_composer = thread_drawer.locator("sync-message-composer")
    await thread_composer.locator('textarea[data-canon="composer"]').fill(reply_text)
    await thread_composer.locator('button.send').click()
    await expect(
        thread_drawer.locator("sync-message-bubble").get_by_text(reply_text, exact=True)
    ).to_be_visible(timeout=30_000)
    await expect(thread_drawer.locator(".header")).to_be_visible()
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_user_reacts_and_edits_own_message(
    sync_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    first_text = f"Текст до правки {unique_id}"
    edited_text = f"Исправлено {unique_id}"

    await _seed_topic_channel(sync_ui, ui_page_system, unique_id)

    composer = ui_page_system.locator("sync-message-composer")
    await composer.locator('textarea[data-canon="composer"]').fill(first_text)
    await composer.locator('button.send').click()
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(first_text, exact=True)
    ).to_be_visible(timeout=30_000)
    channel_name_only = f"Канал тредов {unique_id}"
    channel_id = await sync_api_channel_id_by_name(sync_ui.origin, auth_token_system, channel_name_only)
    message_id = await sync_api_find_message_id_with_text(
        sync_ui.origin, auth_token_system, channel_id, first_text
    )
    await sync_api_react_to_message(
        sync_ui.origin, auth_token_system, channel_id, message_id, "👍"
    )
    _ = await ui_page_system.reload(wait_until="domcontentloaded")
    await sync_ui.expect_shell(ui_page_system)
    await sync_sidebar_channel_nav(ui_page_system, channel_name_only).click()
    await expect(ui_page_system.locator("sync-message-bubble .reaction").first).to_be_visible(
        timeout=30_000
    )
    bubble = ui_page_system.locator("sync-message-bubble").filter(has_text=first_text)
    await _open_message_context_menu(ui_page_system, bubble)
    await _click_context_item(ui_page_system, "Редактировать", "Edit")
    await composer.locator('textarea[data-canon="composer"]').fill(edited_text)
    await composer.locator('button.send').click()
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(edited_text, exact=True)
    ).to_be_visible(timeout=30_000)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_user_deletes_own_message(
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    msg_text = f"Удалить это {unique_id}"

    await _seed_topic_channel(sync_ui, ui_page_system, unique_id)

    composer = ui_page_system.locator("sync-message-composer")
    await composer.locator('textarea[data-canon="composer"]').fill(msg_text)
    await composer.locator('button.send').click()
    bubble = ui_page_system.locator("sync-message-bubble").filter(has_text=msg_text)
    await expect(bubble).to_be_visible(timeout=30_000)
    await sync_e2e_dismiss_pwa_install_banner(ui_page_system)
    await _open_message_context_menu(ui_page_system, bubble)
    await _click_context_item(ui_page_system, "Удалить", "Delete")
    await expect(bubble).to_be_hidden(timeout=30_000)
