"""E2E: звонок в канале и страница входа по ссылке."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.flows_e2e_helpers import flows_seed_ui_mail_mailbox
from tests.ui.e2e.sync_e2e_helpers import (
    sync_click_channel_call_button,
    sync_e2e_create_topic_channel_and_open,
    sync_e2e_open,
    sync_sidebar_channel_nav,
)
from tests.ui.e2e.ui_gallery import capture_dialog
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


async def _ensure_overlay_chat_open(overlay) -> None:
    chat_input = overlay.locator("sync-message-composer textarea")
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
    await sync_e2e_open(sync_ui, ui_page_system)
    await sync_e2e_create_topic_channel_and_open(
        ui_page_system,
        unique_id,
        channel_prefix="Канал звонка",
    )

    await sync_click_channel_call_button(ui_page_system)
    await expect(ui_page_system.locator("sync-app")).to_have_attribute(
        "data-call-active", "", timeout=90_000
    )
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
    await ui_page_system.set_viewport_size({"width": 320, "height": 568})
    controls = overlay.locator(".controls--compact")
    await expect(controls.locator("button.ctrl")).to_have_count(6)
    bounds = await controls.locator("button.ctrl").evaluate_all(
        "els => els.map(el => el.getBoundingClientRect().toJSON())",
    )
    assert all(0 <= r["left"] and r["right"] <= 320 and r["width"] >= 44 for r in bounds), bounds
    assert len({round(r["top"]) for r in bounds}) == 1, bounds
    await capture_dialog(ui_page_system, "sync", "sync.call_overlay", "320")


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
    tmp_path: Path,
) -> None:
    main_text = f"Сообщение до звонка {unique_id}"
    overlay_text = f"Сообщение из оверлея {unique_id}"

    await sync_e2e_open(sync_ui, ui_page_system)
    await sync_e2e_create_topic_channel_and_open(
        ui_page_system,
        unique_id,
        channel_prefix="Канал чата звонка",
    )
    composer = ui_page_system.locator("sync-channel-page sync-message-composer")
    await expect(composer).to_be_visible()
    filename = f"sync-{unique_id}.txt"
    contents = f"План звонка {unique_id}".encode()
    await composer.locator("input#filepick").set_input_files({
        "name": filename, "mimeType": "text/plain", "buffer": contents,
    })
    await expect(composer.locator(".att").filter(has_text=filename)).to_be_visible(timeout=30_000)
    await composer.locator('textarea[data-canon="composer"]').fill(main_text)
    await composer.locator("button.send").click()
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(main_text, exact=True)
    ).to_be_visible(timeout=30_000)

    draft = "Сохранить в основном чате"
    await composer.locator("textarea").fill(draft)
    await sync_click_channel_call_button(ui_page_system)
    overlay = ui_page_system.locator("sync-call-overlay-modal")
    await expect(overlay).to_be_visible(timeout=30_000)
    await _ensure_overlay_chat_open(overlay)
    await expect(overlay.locator(".chat-text").get_by_text(main_text, exact=True)).to_be_visible(
        timeout=30_000
    )

    main_file = ui_page_system.locator("sync-message-bubble sync-message-file").filter(has_text=filename)
    call_file = overlay.locator("sync-message-file").filter(has_text=filename)
    await expect(call_file.get_by_role("button", name=re.compile(re.escape(filename)))).to_be_visible()
    link = call_file.locator("a[download]")
    await expect(link).to_have_attribute("download", filename)
    href = await link.get_attribute("href")
    assert href and "/api/v1/files/download/" in href
    await expect(main_file.locator("a[download]")).to_have_attribute("href", href)
    async with ui_page_system.expect_download() as downloaded:
        await link.click()
    download = await downloaded.value
    path = tmp_path / filename
    await download.save_as(path)
    assert path.read_bytes() == contents
    panel = overlay.locator("sync-message-composer")
    field = panel.locator("textarea")
    await expect(field).to_have_value("")
    await field.fill(overlay_text)
    second_name = f"answer-{unique_id}.txt"
    second_bytes = f"Решение на встрече {unique_id}".encode()
    await panel.locator("input#filepick").set_input_files({
        "name": second_name, "mimeType": "text/plain", "buffer": second_bytes,
    })
    await expect(panel.locator(".att").filter(has_text=second_name)).to_be_visible(timeout=30_000)
    await overlay.locator(".chat-close").click()
    await expect(panel).to_have_count(0)
    await _ensure_overlay_chat_open(overlay)
    await expect(field).to_have_value(overlay_text)
    await expect(panel.locator(".att")).to_have_count(1)
    await expect(composer.locator("textarea")).to_have_value(draft)
    await expect(composer.locator(".att")).to_have_count(0)
    await panel.locator("button.send").click()
    await expect(overlay.locator(".chat-text").get_by_text(overlay_text, exact=True)).to_be_visible(
        timeout=30_000
    )

    await overlay.locator("button.ctrl.hangup").click()
    await expect(ui_page_system.locator("sync-app")).not_to_have_attribute(
        "data-call-active", "", timeout=30_000
    )
    await expect(composer.locator("textarea")).to_have_value(draft)
    answer = ui_page_system.locator("sync-message-bubble").filter(has_text=overlay_text)
    await expect(answer).to_have_count(1)
    await expect(answer.locator('platform-icon[name="check"], platform-icon[name="check-double"]')).to_have_count(1)
    await expect(answer.locator("a[download]")).to_have_attribute("download", second_name)
    async with ui_page_system.expect_download() as downloaded_back:
        await answer.locator("a[download]").click()
    saved = tmp_path / second_name
    await (await downloaded_back.value).save_as(saved)
    assert saved.read_bytes() == second_bytes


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

    await sync_e2e_open(sync_ui, ui_page_system)
    await sync_e2e_create_topic_channel_and_open(
        ui_page_system,
        unique_id,
        channel_prefix="Основной канал",
    )

    await (
        ui_page_system.locator("sync-chat-list .header-action-btn")
        .filter(has=ui_page_system.locator("platform-icon[name='phone-plus']"))
        .first.click()
    )
    overlay = ui_page_system.locator("sync-call-overlay-modal")
    await expect(overlay).to_be_visible(timeout=30_000)
    await _ensure_overlay_chat_open(overlay)

    await overlay.locator("sync-message-composer textarea").fill(adhoc_text)
    await overlay.locator("sync-message-composer button.send").click()
    await expect(overlay.locator(".chat-text").get_by_text(adhoc_text, exact=True)).to_be_visible(
        timeout=30_000
    )

    header = ui_page_system.locator("sync-channel-page sync-chat-header .title").first
    await expect(header).to_have_text(re.compile(r"^(?:Встреча|Meeting) — .+\d.*$"))
    header_title = (await header.inner_text()).strip()

    await overlay.locator("button.ctrl.hangup").click()
    await expect(ui_page_system.locator("sync-app")).not_to_have_attribute(
        "data-call-active", "", timeout=30_000
    )

    await sync_sidebar_channel_nav(ui_page_system, base_channel_name).click()
    await expect(ui_page_system.locator("sync-channel-page")).to_be_visible()
    await sync_sidebar_channel_nav(ui_page_system, header_title).click()
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(adhoc_text, exact=True)
    ).to_be_visible(timeout=30_000)


@pytest.mark.scenario(
    service="sync",
    tag="calls",
    doc_slug="scheduled-call-link",
    title="Sync: встреча по расписанию с гостевой ссылкой",
    title_en="Sync: scheduled meeting with a guest link",
    description=(
        "**Для чего:** назначить видеовстречу в Sync и получить ссылку для гостей.\n\n"
        "**Какие проблемы решает:** перед отправкой приглашения можно сверить время "
        "и убедиться, что у встречи есть ссылка.\n\n"
        "**Результат:** в календаре сохранена встреча, а в её карточке есть ссылка для подключения."
    ),
    description_en=(
        "**Purpose:** schedule a Sync video meeting with a guest link.\n\n"
        "**Problem:** check the time and join link before sending the invitation.\n\n"
        "**Result:** the calendar entry contains a link that guests can use to join."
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
    await sync_e2e_open(sync_ui, page)

    await flows_seed_ui_mail_mailbox(frontend_di, unique_id=unique_id)

    await page.goto(f"{sync_ui.origin}/sync/calls/scheduled", wait_until="domcontentloaded")
    scheduled = page.locator("platform-calendar[meetings-only]")
    await expect(scheduled.locator(".calendar-panel[aria-busy=false]")).to_be_visible(
        timeout=30_000
    )
    await scenario.step(
        "Откройте календарь встреч",
        page,
        screenshot_name="schedule",
        label_en="Open Scheduled meetings",
        details="В Sync откройте раздел «Встречи». На телефоне выберите день в полосе недели.",
        details_en="Open Meetings in Sync. On a phone, choose a day from the week strip.",
        focus=None,
    )

    create_btn = scheduled.locator(".toolbar-create, .day-empty platform-button").first
    await expect(create_btn).to_be_visible(timeout=15_000)
    await create_btn.click()
    create_modal = scheduled.locator(".event-dialog")
    await expect(create_modal).to_be_visible(timeout=15_000)

    meeting_title = f"Планёрка {unique_id[:6]}"
    title_input = create_modal.locator(".event-compose-title-input")
    await title_input.fill(meeting_title)
    when = (datetime.now(timezone.utc) + timedelta(days=4)).replace(
        hour=14,
        minute=0,
        second=0,
        microsecond=0,
    )
    pickers = create_modal.locator('platform-date-picker[mode="datetime"]')
    for index, value in enumerate((when, when + timedelta(minutes=45))):
        await pickers.nth(index).evaluate(
            """(el, value) => {
                el.value = value;
                el.dispatchEvent(new CustomEvent("change", { detail: { value }, bubbles: true, composed: true }));
            }""",
            value.strftime("%Y-%m-%dT%H:%M"),
        )
    await scenario.step(
        "Укажите название, начало и конец встречи",
        page,
        screenshot_name="create-modal-filled",
        label_en="Set the meeting title, start and end",
        details=(
            "Нажмите «+», введите название и выберите дату и время начала и окончания встречи."
        ),
        details_en=(
            "Click the plus button, enter a title and select the start and end dates and times."
        ),
        focus=title_input,
    )

    await create_modal.locator(".event-compose-submit-btn").click()
    await expect(create_modal).to_be_hidden()
    item = scheduled.locator(".event-chip").filter(has_text=meeting_title)
    await expect(item).to_be_visible(timeout=30_000)
    await scenario.step(
        "Встреча появилась в календаре",
        page,
        screenshot_name="meeting-in-calendar",
        label_en="Meeting appears in the calendar",
        details=(
            "После создания встреча сразу видна в календаре с датой проведения. "
            "Ссылку можно отправить гостям — они подключатся без аккаунта."
        ),
        details_en=(
            "Once created, the meeting appears in the calendar with its date. "
            "Share the link with guests — they can join without an account."
        ),
        focus=None,
    )

    await item.click()
    edit_modal = create_modal
    await expect(edit_modal).to_be_visible(timeout=15_000)
    await expect(edit_modal.locator(".event-compose-join-link")).to_have_attribute(
        "href", re.compile(r".+")
    )
    await expect(edit_modal.locator(".event-compose-title-input")).to_have_value(meeting_title)
    await scenario.step(
        "Проверьте созданную встречу",
        page,
        screenshot_name="edit-modal",
        label_en="Verify the created meeting",
        details=(
            "**Демонстрация результата.** Откройте встречу в календаре. Сверьте время и название, "
            "затем найдите ссылку Sync в карточке.\n\n"
            "**Итог.** Встреча сохранена. Теперь можно скопировать ссылку и пригласить гостей."
        ),
        details_en=(
            "**Result demonstration.** Open the calendar entry. Check the title and time, "
            "then locate the Sync link.\n\n"
            "**Summary.** The meeting is saved. You can copy the link and invite your guests."
        ),
        focus=None,
    )

    updated_title = f"Итоги {unique_id[:6]}"
    await edit_modal.locator(".event-compose-title-input").fill(updated_title)
    await edit_modal.locator(".event-compose-submit-btn").click()
    await expect(edit_modal).to_be_hidden(timeout=15_000)
    updated_item = scheduled.locator(".event-chip").filter(has_text=updated_title)
    await expect(updated_item).to_be_visible(timeout=15_000)
    await page.reload(wait_until="domcontentloaded")
    await expect(scheduled.locator(".calendar-panel[aria-busy=false]")).to_be_visible(
        timeout=30_000
    )
    if await scheduled.locator(".week-strip").count():
        if await scheduled.locator(".strip-day[aria-current=date]").evaluate(
            "day => Array.from(day.parentElement.children).indexOf(day) + 4 >= 7"
        ):
            await scheduled.locator(".toolbar-right button.btn-icon").nth(1).click()
        await scheduled.locator(".strip-day").nth(when.weekday()).click()
    elif await scheduled.locator(f'.month-cell[data-iso="{when.date()}"]').count() == 0:
        await scheduled.locator(".toolbar-left button.btn-icon").nth(1).click()
    await expect(updated_item).to_have_count(1, timeout=30_000)
    await updated_item.click()
    await expect(edit_modal.locator(".event-compose-title-input")).to_have_value(
        updated_title,
        timeout=15_000,
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.no_test_doubles
@pytest.mark.timeout(180, func_only=True)
async def test_employee_picker_two_tiles_and_removal(
    sync_ui: AppUI, ui_user_system, ui_user_system_member, di, unique_id: str, tmp_path, no_media_browser
) -> None:
    """No simulated devices. The meeting host can manage employees even without a microphone."""
    from tests.sync.employee_helpers import employee_flow
    from tests.ui.e2e.sync_employee_call import employee_call

    company, owner = ui_user_system.company_id, ui_user_system.user_id
    assert company and owner and ui_user_system.token
    assert ui_user_system_member.token and ui_user_system_member.user_id
    async with (
        employee_flow(company, f"ui_a_{unique_id}", owner, di, name="Алиса") as first,
        employee_flow(company, f"ui_b_{unique_id}", owner, di, name="Максим") as second,
        employee_call(
            sync_ui, ui_user_system, ui_user_system_member, unique_id, tmp_path, (first, second),
            browser=no_media_browser,
        ) as call,
    ):
        page, overlay, channel, open_client = call
        for width, height in ((320, 568), (844, 390), (1440, 900)):
            await page.set_viewport_size({"width": width, "height": height})
            await expect(overlay.locator(".ai-mark")).to_have_count(2)
            for uid, name in ((first, "Алиса"), (second, "Максим")):
                tile = overlay.locator(f'[data-tile-key="{uid}"]')
                await expect(tile.locator(".employee-ask")).to_be_visible()
                await expect(tile.locator(".ai-mark")).to_have_text(re.compile("ИИ|AI"))
                label = tile.locator(".participant-name")
                await expect(label).to_have_text(name)
                assert await label.evaluate("el => el.scrollWidth <= el.clientWidth")
                controls = []
                for selector in (".employee-note", ".employee-ask"):
                    control = tile.locator(selector)
                    await expect(control).to_have_accessible_name(re.compile(name))
                    await control.click(trial=True)
                    rect = await control.bounding_box()
                    assert rect and rect["width"] >= 40 and rect["height"] >= 40
                    assert 0 <= rect["x"] <= width - rect["width"]
                    assert 0 <= rect["y"] <= height - rect["height"]
                    controls.append(rect)
                note, ask = controls
                assert note["y"] == ask["y"] and note["width"] == ask["width"]
                assert note["x"] + note["width"] < ask["x"]
            await page.screenshot(path=tmp_path / f"employee-call-{width}.png")
            if width == 320:
                # A denied mic must not leave an unfinishable recording open.
                await overlay.locator(".employee-note").first.click()
                await expect(
                    page.get_by_text(
                        re.compile("Включите микрофон встречи|Unmute the meeting microphone")
                    ).first
                ).to_be_visible()
                await expect(
                    overlay.locator(".employee-ask platform-icon[name=mic]")
                ).to_have_count(2)
                await expect(overlay.locator(".employee-note[data-filled]")).to_have_count(0)
        peer = await open_client(ui_user_system_member.token, "member")
        await sync_sidebar_channel_nav(peer, channel).click()
        await peer.locator("sync-message-bubble button.call-join-btn").first.click()
        peer_overlay = peer.locator("sync-call-overlay-modal")
        await expect(peer_overlay.locator(".ai-mark")).to_have_count(2, timeout=30_000)
        for view in (overlay, peer_overlay):
            await expect(view.locator("sync-call-route button[data-route=sfu]")).to_be_visible()
        await expect(peer_overlay.locator(".employee-picker")).to_have_count(0)
        await expect(peer_overlay.locator(".employee-ask")).to_have_count(2)
        await expect(peer_overlay.locator(".employee-note")).to_have_count(2)
        await expect(overlay.locator(".tile")).to_have_count(4, timeout=15_000)
        host_label = peer_overlay.locator(f'[data-tile-key="{owner}"] .participant-name')
        await expect(host_label).to_have_text("System User 1")
        await peer.screenshot(path=tmp_path / "employee-call-member.png")
        await page.emulate_media(reduced_motion="reduce")
        first_tile = overlay.locator(f'[data-tile-key="{first}"]')
        await first_tile.locator(".tile-actions").click()
        await first_tile.locator(".tile-action-menu button").click()
        await expect(first_tile).to_have_count(0, timeout=15_000)
        await expect(overlay.locator(".ai-mark")).to_have_count(1)
        await expect(peer_overlay.locator(f'[data-tile-key="{first}"]')).to_have_count(
            0, timeout=15_000
        )
        await expect(peer_overlay.locator(".ai-mark")).to_have_count(1)
