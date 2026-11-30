"""E2E: полный рабочий маршрут по сервису Sync."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from playwright.async_api import Page, expect
from pydantic import ConfigDict, TypeAdapter

from tests.ui.e2e.sync_e2e_helpers import (
    sync_api_add_channel_member,
    sync_api_channel_id_by_name,
    sync_api_post_plain_message,
    sync_e2e_click_create_channel,
    sync_e2e_click_platform_button,
    sync_e2e_dismiss_pwa_install_banner,
    sync_e2e_expect_company_member_loaded,
    sync_e2e_expect_ws_open,
    sync_e2e_open_sync_defaults,
    sync_sidebar_channel_nav,
    sync_sidebar_channel_settings_gear,
)
from tests.ui.harness import AppUI
from tests.ui.personas import UiTestUser

_STRICT_STRING = TypeAdapter(str, config=ConfigDict(strict=True))

# Минимальный PNG 1x1. Нужен только как реальное вложение для проверки upload flow.
_MIN_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xdb\x00\x00\x00\x00IEND\xaeB`\x82"
)


async def _send_text_message(page: Page, text: str) -> None:
    composer = page.locator("sync-message-composer").first
    await expect(composer).to_be_visible(timeout=8_000)
    await composer.locator('textarea[data-canon="composer"]').fill(text)
    _ = await composer.locator("button.send").evaluate_handle("(el) => el.click()")
    await expect(
        page.locator("sync-message-bubble").get_by_text(text, exact=True)
    ).to_be_visible(timeout=8_000)


async def _open_message_context_menu(page: Page, text: str) -> None:
    bubble = page.locator("sync-message-bubble").filter(has_text=text).first
    await expect(bubble).to_be_visible(timeout=8_000)
    await bubble.click(button="right")
    await expect(
        page.locator("sync-message-context-menu platform-popover")
    ).to_have_attribute(
        "open",
        "",
        timeout=5_000,
    )


async def _click_context_item(page: Page, *labels: str) -> None:
    pattern = re.compile("|".join(re.escape(label) for label in labels))
    item = page.locator("sync-message-context-menu").locator(".item").filter(
        has_text=pattern
    ).first
    await expect(item).to_be_visible(timeout=5_000)
    await item.click()


@pytest.mark.asyncio
@pytest.mark.e2e
async def test_sync_complete_service_guide(
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    auth_token_system: str,
    auth_token_system_user2: str,
    ui_user_system_member: UiTestUser,
    tmp_path: Path,
) -> None:
    peer_uid = ui_user_system_member.user_id
    if not isinstance(peer_uid, str) or peer_uid == "":
        raise AssertionError("ui_user_system_member.user_id обязателен для полного маршрута.")

    channel_name = f"Полный маршрут {unique_id}"
    intro_text = f"Стартовая заметка {unique_id}"
    mention_text_tail = "посмотри, пожалуйста"
    attachment_caption = f"Скрин к обсуждению {unique_id}"
    reply_text = f"Ответ в треде {unique_id}"
    peer_message_text = f"Сообщение коллеги {unique_id}"

    _ = await ui_page_system.add_init_script(
        """
        (() => {
            window.localStorage.setItem('platform_locale', 'ru');
            document.cookie = 'language=ru; path=/; SameSite=Lax';
            document.documentElement.lang = 'ru';
        })();
        """
    )

    await sync_ui.open(ui_page_system)
    await sync_ui.expect_shell(ui_page_system)
    await sync_e2e_dismiss_pwa_install_banner(ui_page_system)
    await sync_e2e_expect_ws_open(ui_page_system)
    await expect(ui_page_system.locator("sync-chat-list")).to_be_visible(timeout=30_000)
    await expect(
        ui_page_system.locator("sync-chat-list platform-sidebar-namespace-select")
    ).to_have_count(
        0
    )
    await sync_e2e_expect_ws_open(ui_page_system)
    namespace_modal = await sync_e2e_open_sync_defaults(ui_page_system)
    for index in range(2):
        switch = namespace_modal.locator("platform-switch").nth(index)
        # Дефолты company workspace живут между тестами одного worker — клик
        # по уже включённому switch выключает его (checked attribute → null).
        if await switch.get_attribute("checked") is None:
            await switch.click()
        await expect(switch).to_have_attribute("checked", "", timeout=5_000)
    await sync_e2e_click_platform_button(namespace_modal, "Сохранить", "Save")
    await expect(namespace_modal).to_be_hidden(timeout=8_000)

    await sync_e2e_click_create_channel(ui_page_system)
    create_modal = ui_page_system.locator("sync-channel-create-modal")
    await expect(create_modal).to_be_visible(timeout=8_000)
    await create_modal.locator("input.field-pill-input").first.fill(channel_name)
    # В форме создания три переключателя: private, transcribe, speech-to-chat.
    for index in (1, 2):
        switch = create_modal.locator("platform-switch").nth(index)
        if await switch.get_attribute("checked") is None:
            await switch.click()
        await expect(switch).to_have_attribute("checked", "", timeout=5_000)
    await sync_e2e_click_platform_button(create_modal, "Создать", "Create")
    await expect(sync_sidebar_channel_nav(ui_page_system, channel_name)).to_be_visible(
        timeout=8_000
    )
    await sync_sidebar_channel_nav(ui_page_system, channel_name).click()
    await expect(ui_page_system.locator("sync-channel-page")).to_be_visible(timeout=8_000)

    channel_id = await sync_api_channel_id_by_name(
        sync_ui.origin,
        auth_token_system,
        channel_name,
    )
    await sync_api_add_channel_member(
        sync_ui.origin,
        auth_token_system,
        channel_id,
        peer_uid,
    )
    await sync_e2e_expect_company_member_loaded(ui_page_system, peer_uid)

    await _send_text_message(ui_page_system, intro_text)

    # Mention popup читает syncCompanyMembers — догружаем перед @.
    await sync_e2e_expect_company_member_loaded(ui_page_system, peer_uid)
    await sync_e2e_dismiss_pwa_install_banner(ui_page_system)
    composer = ui_page_system.locator("sync-message-composer").first
    textarea = composer.locator('textarea[data-canon="composer"]')
    await expect(textarea).to_be_visible(timeout=10_000)
    # Полный user_id + явный InputEvent: press_sequentially иногда не открывает popup в Lit.
    _ = await textarea.evaluate_handle(
        """(el, peerUid) => {
            el.focus();
            el.value = '@' + peerUid;
            el.setSelectionRange(el.value.length, el.value.length);
            el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText' }));
        }""",
        peer_uid,
    )
    popup = composer.locator(".mention-popup")
    await expect(popup).to_be_visible(timeout=20_000)
    member_btn = composer.locator(f'.mention-popup .item[data-user-id="{peer_uid}"]')
    await expect(member_btn).to_be_visible(timeout=15_000)
    await member_btn.click()
    await textarea.click()
    await textarea.press_sequentially(mention_text_tail)
    _ = await composer.locator("button.send").evaluate_handle("(el) => el.click()")
    mention_bubble = ui_page_system.locator("sync-message-bubble").last
    peer_display_name = _STRICT_STRING.validate_python(
        await ui_page_system.evaluate(
            """(userId) => {
                const bus = window.__PLATFORM_BUS__;
                if (!bus || typeof bus.getState !== 'function') {
                    throw new Error('__PLATFORM_BUS__ unavailable');
                }
                const slice = bus.getState().syncCompanyMembers;
                const items = slice && Array.isArray(slice.items) ? slice.items : [];
                const member = items.find((m) => m && m.user_id === userId);
                if (!member) {
                    throw new Error('peer missing in syncCompanyMembers');
                }
                if (typeof member.name === 'string' && member.name.length > 0) return member.name;
                if (typeof member.display_name === 'string' && member.display_name.length > 0) {
                    return member.display_name;
                }
                return userId;
            }""",
            peer_uid,
        )
    )
    await expect(mention_bubble.locator(".body .mention")).to_contain_text(
        peer_display_name,
        timeout=8_000,
    )
    await expect(mention_bubble.locator(".body")).to_contain_text(mention_text_tail)

    png_path = tmp_path / "sync-guide.png"
    _ = png_path.write_bytes(_MIN_PNG)
    file_input = composer.locator("input#photopick")
    await expect(file_input).to_be_attached(timeout=5_000)
    await file_input.set_input_files(str(png_path))
    await expect(composer.locator(".att").filter(has_text="sync-guide.png")).to_be_visible(
        timeout=8_000
    )
    await textarea.fill(attachment_caption)
    _ = await composer.locator("button.send").evaluate_handle("(el) => el.click()")
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(
            attachment_caption,
            exact=True,
        )
    ).to_be_visible(timeout=5_000)
    await expect(
        ui_page_system.locator("sync-message-bubble .image-wrap img").last
    ).to_be_visible(timeout=8_000)

    await _open_message_context_menu(ui_page_system, intro_text)
    await _click_context_item(ui_page_system, "Закрепить", "Pin")
    await expect(ui_page_system.locator("sync-pin-strip .row")).to_be_visible(
        timeout=8_000
    )

    await _open_message_context_menu(ui_page_system, intro_text)
    await _click_context_item(ui_page_system, "Открыть тред", "Open thread")
    thread_drawer = ui_page_system.locator("sync-thread-drawer")
    await expect(thread_drawer).to_have_attribute("open", "", timeout=8_000)
    thread_composer = thread_drawer.locator("sync-message-composer")
    await thread_composer.locator('textarea[data-canon="composer"]').fill(reply_text)
    _ = await thread_composer.locator("button.send").evaluate_handle("(el) => el.click()")
    await expect(
        thread_drawer.locator("sync-message-bubble").get_by_text(reply_text, exact=True)
    ).to_be_visible(timeout=8_000)
    await thread_drawer.locator("button.close").click()
    await expect(thread_drawer).not_to_have_attribute("open", "", timeout=5_000)

    await sync_sidebar_channel_settings_gear(ui_page_system, channel_name).click()
    settings_modal = ui_page_system.locator("sync-channel-edit-modal")
    await expect(settings_modal).to_be_visible(timeout=8_000)
    await sync_e2e_click_platform_button(settings_modal, "Сохранить", "Save")
    await expect(settings_modal).to_be_hidden(timeout=8_000)

    await sync_api_post_plain_message(
        sync_ui.origin,
        auth_token_system_user2,
        channel_id,
        peer_message_text,
    )
    _ = await ui_page_system.reload(wait_until="domcontentloaded")
    await sync_ui.expect_shell(ui_page_system)
    await sync_e2e_expect_ws_open(ui_page_system)
    await sync_sidebar_channel_nav(ui_page_system, channel_name).click()
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(
            peer_message_text,
            exact=True,
        )
    ).to_be_visible(timeout=5_000)
    peer_bubble = ui_page_system.locator("sync-message-bubble").filter(
        has_text=peer_message_text
    )
    await peer_bubble.locator(".sender").click()
    user_modal = ui_page_system.locator("platform-user-info-modal")
    await expect(user_modal).to_be_visible(timeout=8_000)
    await expect(user_modal.get_by_text(peer_display_name, exact=False)).to_be_visible()
    await expect(user_modal.get_by_text(re.compile(r"Каналы вместе|Shared channels"))).to_be_visible()
