"""E2E: звонок в канале и страница входа по ссылке."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.flows_e2e_helpers import flows_seed_ui_mail_mailbox
from tests.ui.e2e.sync_e2e_helpers import (
    sync_e2e_create_topic_channel_and_open,
    sync_e2e_open_with_namespace,
    sync_sidebar_channel_nav,
)
from tests.ui.e2e.ui_gallery import capture_dialog
from tests.ui.harness import AppUI, ui_set_platform_field
from tests.ui.scenario_doc import ScenarioRecorder


async def _click_channel_call_button(page: Page) -> None:
    call_button = page.locator("sync-chat-header button.icon-btn.accent").first
    await expect(call_button).to_be_visible(timeout=30_000)
    await call_button.click()


async def _ensure_overlay_chat_open(overlay) -> None:
    chat_input = overlay.locator("textarea.chat-input")
    if await chat_input.is_visible(timeout=1_000):
        return
    toggle = overlay.locator(
        'button.ctrl[title="Показать чат"], button.ctrl[title="Show chat"]'
    ).first
    await expect(toggle).to_be_visible(timeout=30_000)
    await toggle.click()
    await expect(chat_input).to_be_visible(timeout=30_000)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_user_starts_channel_call_overlay(
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="call")
    await sync_e2e_create_topic_channel_and_open(
        ui_page_system,
        unique_id,
        channel_prefix="Канал звонка",
    )

    await _click_channel_call_button(ui_page_system)
    await expect(ui_page_system.locator("sync-app")).to_have_attribute("data-call-active", "", timeout=90_000)
    overlay = ui_page_system.locator("sync-call-overlay-modal")
    await expect(overlay).to_be_visible(timeout=15_000)
    # Звонок обязан дойти до активного состояния: room.connect завершён,
    # локальные медиа включаются фоном и статус не блокируются ими.
    await ui_page_system.wait_for_function(
        "() => document.querySelector('sync-call-overlay-modal')?._status === 'active'",
        timeout=60_000,
    )
    await expect(overlay.locator(".stage")).to_be_visible()
    await capture_dialog(ui_page_system, "sync", "sync.call_overlay", "desktop")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(60)
async def test_call_join_page_shows_error_for_invalid_token(
    sync_ui: AppUI,
    page: Page,
) -> None:
    await page.goto(f"{sync_ui.origin}/sync/join/invalid-token-e2e", wait_until="domcontentloaded")
    await expect(page.locator("sync-call-join-page .error-text")).to_contain_text(
        re.compile(
            r"Ссылка не найдена или истекла|Не удалось загрузить информацию о звонке|"
            r"Link not found or expired|Could not load call information"
        ),
        timeout=30_000,
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_call_overlay_channel_chat_syncs_with_main_chat(
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    main_text = f"Сообщение до звонка {unique_id}"
    overlay_text = f"Сообщение из оверлея {unique_id}"

    await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="overlay")
    await sync_e2e_create_topic_channel_and_open(
        ui_page_system,
        unique_id,
        channel_prefix="Канал чата звонка",
    )
    composer = ui_page_system.locator("sync-message-composer")
    await expect(composer).to_be_visible()
    await composer.locator('textarea[data-canon="composer"]').fill(main_text)
    await composer.locator('button.send').click()
    await expect(ui_page_system.locator("sync-message-bubble").get_by_text(main_text, exact=True)).to_be_visible(
        timeout=30_000
    )

    await _click_channel_call_button(ui_page_system)
    overlay = ui_page_system.locator("sync-call-overlay-modal")
    await expect(overlay).to_be_visible(timeout=30_000)
    await _ensure_overlay_chat_open(overlay)
    await expect(overlay.locator(".chat-text").get_by_text(main_text, exact=True)).to_be_visible(timeout=30_000)

    await overlay.locator("textarea.chat-input").fill(overlay_text)
    await overlay.locator("button.chat-send").click()
    await expect(overlay.locator(".chat-text").get_by_text(overlay_text, exact=True)).to_be_visible(
        timeout=30_000
    )

    await overlay.locator("button.ctrl.hangup").click()
    await expect(ui_page_system.locator("sync-app")).not_to_have_attribute("data-call-active", "", timeout=30_000)
    await expect(ui_page_system.locator("sync-message-bubble").get_by_text(overlay_text, exact=True)).to_be_visible(
        timeout=30_000
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_adhoc_call_channel_is_visible_and_survives_channel_switch(
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    base_channel_name = f"Основной канал {unique_id}"
    adhoc_text = f"Adhoc сообщение {unique_id}"

    await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="adhoc")
    await sync_e2e_create_topic_channel_and_open(
        ui_page_system,
        unique_id,
        channel_prefix="Основной канал",
    )

    await ui_page_system.locator(
        "sync-chat-list .header-action-btn"
    ).filter(
        has=ui_page_system.locator("platform-icon[name='phone-plus']")
    ).first.click()
    overlay = ui_page_system.locator("sync-call-overlay-modal")
    await expect(overlay).to_be_visible(timeout=30_000)
    await _ensure_overlay_chat_open(overlay)

    await overlay.locator("textarea.chat-input").fill(adhoc_text)
    await overlay.locator("button.chat-send").click()
    await expect(overlay.locator(".chat-text").get_by_text(adhoc_text, exact=True)).to_be_visible(
        timeout=30_000
    )

    header_title = (
        await ui_page_system.locator("sync-channel-page sync-chat-header .title").first.inner_text()
    ).strip()
    assert not header_title.startswith("meet_")
    assert any(ch.isdigit() for ch in header_title)

    await overlay.locator("button.ctrl.hangup").click()
    await expect(ui_page_system.locator("sync-app")).not_to_have_attribute("data-call-active", "", timeout=30_000)

    await sync_sidebar_channel_nav(ui_page_system, base_channel_name).click()
    await expect(ui_page_system.locator("sync-channel-page")).to_be_visible()
    await sync_sidebar_channel_nav(ui_page_system, header_title).click()
    await expect(ui_page_system.locator("sync-message-bubble").get_by_text(adhoc_text, exact=True)).to_be_visible(
        timeout=30_000
    )


@pytest.mark.scenario(
    service="sync",
    tag="calls",
    doc_slug="scheduled-call-link",
    title="Sync: встреча по расписанию с гостевой ссылкой",
    title_en="Sync: scheduled meeting with a guest link",
    description=(
        "**Для чего:** эта инструкция покажет, как запланировать встречу заранее "
        "и получить ссылку, по которой подключатся участники.\n\n"
        "**Какие проблемы решает:** без ссылки гости не знают, куда заходить, "
        "а список встреч помогает не потерять запланированный звонок.\n\n"
        "**Результат:** встреча создана и видна в списке «Запланированные "
        "встречи», её можно открыть и изменить."
    ),
    description_en=(
        "**What for:** this guide shows how to schedule a meeting in advance "
        "and get a link your guests will use to join.\n\n"
        "**Problems it solves:** without a link guests don't know where to go, "
        "and the meetings list keeps your scheduled calls in one place.\n\n"
        "**Result:** the meeting is created, visible in Scheduled meetings, "
        "and can be opened for editing."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_scheduled_call_link_create_and_edit(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    frontend_di,
) -> None:
    page = ui_page_system
    await sync_e2e_open_with_namespace(sync_ui, page, unique_id, suffix="sched")

    await flows_seed_ui_mail_mailbox(frontend_di, unique_id=unique_id)

    await page.goto(f"{sync_ui.origin}/sync/calls/scheduled", wait_until="domcontentloaded")
    scheduled = page.locator("sync-calls-scheduled-page")
    await expect(scheduled).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте «Запланированные встречи»",
        page,
        screenshot_name="scheduled-empty",
        label_en="Open Scheduled meetings",
        details=(
            "В мобильной нижней навигации или по адресу «Звонки → "
            "Запланированные» откройте список встреч. Пока встреч нет — "
            "список пуст."
        ),
        details_en=(
            "Open the meetings list from the mobile bottom navigation or via "
            "Calls → Scheduled. The list is empty until you create a meeting."
        ),
        focus=None,
    )

    create_btn = scheduled.locator(".actions-row platform-button").first
    await expect(create_btn).to_be_visible(timeout=15_000)
    await create_btn.locator("button").click()
    create_modal = page.locator("sync-call-link-create-modal")
    await expect(create_modal).to_be_visible(timeout=15_000)

    meeting_title = f"Планёрка {unique_id[:6]}"
    fields = create_modal.locator("platform-field")
    await ui_set_platform_field(fields.nth(0), meeting_title)
    when = (datetime.now(timezone.utc) + timedelta(days=1)).replace(second=0, microsecond=0)
    await ui_set_platform_field(fields.nth(1), when.strftime("%Y-%m-%dT%H:%M"))
    await fields.nth(2).evaluate(
        """el => {
            el.value = 45;
            if (typeof el.requestUpdate === 'function') el.requestUpdate();
            el.dispatchEvent(new CustomEvent('change', {
                detail: { value: 45 }, bubbles: true, composed: true,
            }));
        }"""
    )
    await scenario.step(
        "Заполните название, дату и длительность",
        page,
        screenshot_name="create-modal-filled",
        label_en="Fill in title, date and duration",
        details=(
            "Нажмите «Создать встречу», введите название, выберите дату и "
            "время и при необходимости измените длительность в минутах."
        ),
        details_en=(
            "Click Create meeting, enter a title, pick the date and time, "
            "and adjust the duration in minutes if needed."
        ),
        focus=fields.nth(0),
    )

    submit = create_modal.locator("platform-button[variant='primary']")
    await submit.locator("button").click()
    item = scheduled.locator("li.item").filter(has_text=meeting_title)
    await expect(item).to_be_visible(timeout=30_000)
    await scenario.step(
        "Встреча появилась в списке",
        page,
        screenshot_name="meeting-in-list",
        label_en="Meeting appears in the list",
        details=(
            "После создания встреча сразу видна в списке с датой проведения. "
            "Ссылку можно отправить гостям — они подключатся без аккаунта."
        ),
        details_en=(
            "Once created, the meeting appears in the list with its date. "
            "Share the link with guests — they can join without an account."
        ),
        focus=item,
    )

    await item.click()
    edit_modal = page.locator("sync-call-link-edit-modal")
    await expect(edit_modal).to_be_visible(timeout=15_000)
    await expect(edit_modal.locator('platform-field[type="string"] input').first).to_have_value(meeting_title)
    await scenario.step(
        "Проверьте созданную встречу",
        page,
        screenshot_name="edit-modal",
        label_en="Verify the created meeting",
        details=(
            "**Демонстрация результата.** Нажмите на встречу в списке. "
            "В открывшихся настройках видно сохранённое название; здесь встречу "
            "можно переименовать, перенести или удалить.\n\n"
            "**Итог.** Теперь вы умеете создать встречу заранее, найти её в "
            "списке и открыть сохранённые настройки."
        ),
        details_en=(
            "**Result demonstration.** Click the meeting in the list. Its saved "
            "title is visible in the settings, where you can rename, reschedule, "
            "or delete the meeting.\n\n"
            "**Summary.** You can now schedule a meeting, find it in the list, "
            "and open its saved settings."
        ),
        focus=None,
    )
