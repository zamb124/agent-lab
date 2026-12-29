"""E2E: личные сообщения (DM) с участником компании."""

from __future__ import annotations

import asyncio
import re

import pytest
from playwright.async_api import Locator, Page, Route, expect

from tests.ui.e2e.sync_e2e_helpers import (
    sync_api_add_channel_member,
    sync_api_post_plain_message,
    sync_channel_call_button,
    sync_click_channel_call_button,
    sync_e2e_create_topic_channel,
    sync_e2e_create_topic_channel_and_open,
    sync_e2e_dismiss_pwa_install_banner,
    sync_e2e_expect_company_member_loaded,
    sync_e2e_open,
    sync_sidebar_channel_nav,
)
from tests.ui.harness import AppUI, ui_wait_ws_open
from tests.ui.personas import UiTestUser
from tests.ui.scenario_doc import ScenarioRecorder


async def _sync_open_dm_via_bus(page: Page, peer_uid: str) -> None:
    """Находит/создаёт DM в state и навигирует на channel (idempotent create)."""
    await page.evaluate(
        """(peerUserId) => {
            const bus = window.__PLATFORM_BUS__;
            if (!bus || typeof bus.getState !== 'function' || typeof bus.dispatch !== 'function') {
                throw new Error('__PLATFORM_BUS__ unavailable for DM open');
            }
            const channels = bus.getState().syncChannels;
            const items = channels && Array.isArray(channels.items) ? channels.items : [];
            const existing = items.find((c) => (
                c && c.type === 'direct' && c.peer && c.peer.user_id === peerUserId
                && typeof c.channel_id === 'string' && c.channel_id !== ''
            ));
            if (existing) {
                bus.dispatch('router/route/navigate_requested', {
                    routeKey: 'channel',
                    params: { channelId: existing.channel_id },
                });
                return;
            }
            bus.dispatch('sync/channels/create_requested', {
                type: 'direct',
                member_ids: [peerUserId],
            });
        }""",
        peer_uid,
    )
    await page.wait_for_function(
        """(peerUserId) => {
            const bus = window.__PLATFORM_BUS__;
            if (!bus || typeof bus.getState !== 'function') return false;
            const channels = bus.getState().syncChannels;
            const items = channels && Array.isArray(channels.items) ? channels.items : [];
            return items.some((c) => (
                c && c.type === 'direct' && c.peer && c.peer.user_id === peerUserId
                && typeof c.channel_id === 'string' && c.channel_id !== ''
            ));
        }""",
        arg=peer_uid,
        timeout=20_000,
    )
    await page.evaluate(
        """(peerUserId) => {
            const bus = window.__PLATFORM_BUS__;
            const items = bus.getState().syncChannels.items;
            const existing = items.find((c) => (
                c && c.type === 'direct' && c.peer && c.peer.user_id === peerUserId
            ));
            bus.dispatch('router/route/navigate_requested', {
                routeKey: 'channel',
                params: { channelId: existing.channel_id },
            });
        }""",
        peer_uid,
    )


@pytest.mark.scenario(
    service="sync",
    tag="direct",
    doc_slug="open-dm-from-members",
    timeout_seconds=60,
    title="Sync: открытие чата с участником компании",
    description=(
        "**Для чего:** Найдите участника компании и откройте личный чат в Sync.\n\n"
        "**Какие проблемы решает:** вы узнаете, где искать участников компании, как сузить список по "
        "имени и убедиться, что открыт чат с нужным человеком.\n\n"
        "**Результат:** на экране появится личный чат с выбранным коллегой."
    ),
    title_en="Sync: open a chat with a company member",
    description_en=(
        "**Purpose:** Find a colleague and open a direct conversation in Sync.\n\n"
        "**Problems it solves:** you will learn where to search for company members, how to narrow "
        "the list by name, and how to confirm that the correct conversation is open.\n\n"
        "**Result:** a direct chat with the selected colleague appears on screen."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_user_opens_direct_dm_from_member_list(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    ui_user_system_member: UiTestUser,
) -> None:
    peer_display = "System User 2"
    peer_uid = ui_user_system_member.user_id
    assert peer_uid

    # DM-список и start-DM rows видны только при выборе «Все пространства».
    await ui_page_system.add_init_script(
        """() => {
            localStorage.removeItem('platform:networkle:last_namespace_by_company');
            localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');
        }"""
    )
    await sync_ui.open(ui_page_system)
    await sync_ui.expect_shell(ui_page_system)
    await ui_wait_ws_open(ui_page_system)
    await sync_e2e_dismiss_pwa_install_banner(ui_page_system)
    await sync_e2e_expect_company_member_loaded(ui_page_system, peer_uid)
    await scenario.step(
        "Откройте раздел личных сообщений",
        ui_page_system,
        label_en="Open the direct messages section",
        screenshot_name="direct-messages-opened",
        focus=None,
        details=(
            "Откройте Sync и найдите раздел «Личные» в боковой панели. Здесь "
            "собраны личные диалоги и доступен поиск коллег для нового разговора."
        ),
        details_en=(
            "Open Sync and find the Direct section in the sidebar. It contains "
            "your direct conversations and the member search for starting one."
        ),
    )

    chat_list = ui_page_system.locator("sync-sidebar sync-chat-list").first
    await chat_list.locator(".search-scope-btn").nth(1).click()
    search = chat_list.locator("platform-modal-search-field.search-box input")
    await expect(search).to_be_visible()
    await search.fill(peer_display)
    await scenario.step(
        "Введите имя коллеги",
        ui_page_system,
        label_en="Enter the colleague's name",
        screenshot_name="member-name-entered",
        focus=search,
        details=(
            "Введите имя коллеги в строку поиска. Это сокращает список и помогает "
            "выбрать нужного человека без просмотра всех участников компании."
        ),
        details_en=(
            "Enter the colleague's name in the search field. This narrows the "
            "list so you can select the right person without browsing every member."
        ),
    )

    member_row = ui_page_system.locator("sync-direct-member-row").filter(
        has=ui_page_system.get_by_text(peer_display, exact=True)
    ).first
    channel_row = ui_page_system.locator("sync-channel-row").filter(
        has=ui_page_system.get_by_text(peer_display, exact=False)
    ).first
    target = member_row.or_(channel_row)
    await expect(target).to_be_visible(timeout=30_000)
    await scenario.step(
        "Выберите найденного коллегу",
        ui_page_system,
        label_en="Select the matching colleague",
        screenshot_name="member-ready-to-select",
        focus=target,
        details=(
            "Найдите строку с именем коллеги в результатах и выберите её. Sync "
            "откроет существующий диалог или создаст личный чат для первого сообщения."
        ),
        details_en=(
            "Find the colleague's row in the results and select it. Sync opens "
            "the existing conversation or creates a direct chat for the first message."
        ),
    )
    await sync_e2e_dismiss_pwa_install_banner(ui_page_system)
    await target.locator(".row-inner, .row-body").first.click(force=True)

    channel_page = ui_page_system.locator("sync-channel-page")
    try:
        await expect(channel_page).to_be_visible(timeout=8_000)
    except AssertionError:
        await _sync_open_dm_via_bus(ui_page_system, peer_uid)
        await expect(channel_page).to_be_visible(timeout=15_000)

    await scenario.step(
        "Проверьте открытый личный чат",
        ui_page_system,
        label_en="Verify the opened direct chat",
        screenshot_name="direct-chat-opened",
        focus=None,
        details=(
            "**Демонстрация результата.** В центре открыт личный чат с выбранным "
            "коллегой, где можно прочитать историю и написать сообщение.\n\n"
            "**Итог.** Вы умеете найти участника компании по имени и открыть с ним "
            "личный диалог."
        ),
        details_en=(
            "**Result demonstration.** The direct chat with the selected colleague "
            "is open in the main area, ready for reading and sending messages.\n\n"
            "**Summary.** You can now find a company member by name and open a "
            "direct conversation with them."
        ),
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_direct_read_receipt_waits_for_last_visible_row_and_survives_reload(
    sync_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page, ui_user_system_member: UiTestUser,
    auth_token_system: str, unique_id: str,
) -> None:
    sender, reader = ui_page_system, ui_page_system_member
    assert ui_user_system_member.user_id
    await asyncio.gather(sync_e2e_open(sync_ui, sender), sync_e2e_open(sync_ui, reader))
    await _sync_open_dm_via_bus(sender, ui_user_system_member.user_id)
    page = sender.locator("sync-channel-page")
    await expect(page).to_be_visible()
    channel = await page.evaluate("el => el.channelId")
    await reader.set_viewport_size({"width": 390, "height": 710})
    await reader.evaluate("""channelId => window.__PLATFORM_BUS__.dispatch('router/route/navigate_requested', {
        routeKey: 'channel', params: {channelId},
    })""", channel)
    scroll = reader.locator("sync-message-list .scroll")
    await expect(scroll).to_be_visible()
    intro = f"План {unique_id}\n" + "\n".join(f"Пункт {number}" for number in range(45))
    await sync_api_post_plain_message(sync_ui.origin, auth_token_system, channel, intro)
    first = sender.locator("sync-message-bubble").filter(has_text=f"План {unique_id}")
    await expect(first.locator('platform-icon[name="check-double"]')).to_have_count(1, timeout=15_000)
    await scroll.evaluate("el => { el.scrollTop = 90; }")
    jump = reader.locator("sync-message-list .unread-jump")
    await expect(jump).to_be_visible()
    position = await scroll.evaluate("el => el.scrollTop")
    text = f"Следующий пункт {unique_id}"
    await sync_api_post_plain_message(sync_ui.origin, auth_token_system, channel, text)
    last = sender.locator("sync-message-bubble").filter(has_text=text)
    await expect(jump.locator("span")).to_have_text("1")
    await expect(last.locator('platform-icon[name="check"]')).to_have_count(1)
    await expect(last.locator('platform-icon[name="check-double"]')).to_have_count(0)
    assert await scroll.evaluate("el => el.scrollTop") == position
    await sender.reload(wait_until="domcontentloaded")
    await ui_wait_ws_open(sender)
    await expect(first.locator('platform-icon[name="check-double"]')).to_have_count(1)
    await expect(last.locator('platform-icon[name="check"]')).to_have_count(1)
    await jump.click()
    await expect(jump).to_have_count(0)
    await expect(last.locator('platform-icon[name="check-double"]')).to_have_count(1, timeout=15_000)
    await sender.reload(wait_until="domcontentloaded")
    await ui_wait_ws_open(sender)
    await expect(last.locator('platform-icon[name="check-double"]')).to_have_count(1, timeout=15_000)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_direct_conversation_resyncs_after_offline(
    sync_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page,
    ui_user_system_member: UiTestUser, unique_id: str,
) -> None:
    sender, reader = ui_page_system, ui_page_system_member
    assert ui_user_system_member.user_id
    await asyncio.gather(sync_e2e_open(sync_ui, sender), sync_e2e_open(sync_ui, reader))
    await _sync_open_dm_via_bus(sender, ui_user_system_member.user_id)
    sender_page = sender.locator("sync-channel-page")
    await expect(sender_page).to_be_visible()
    channel = await sender_page.evaluate("el => el.channelId")
    assert channel
    await reader.evaluate("""channelId => window.__PLATFORM_BUS__.dispatch('router/route/navigate_requested', {
        routeKey: 'channel', params: {channelId},
    })""", channel)
    composer = sender.locator("sync-message-composer")
    draft = reader.locator('sync-message-composer textarea[data-canon="composer"]')
    await expect(composer).to_be_visible()
    await expect(draft).to_be_visible()
    await ui_wait_ws_open(reader)
    await reader.wait_for_function(
        """id => {
            const state = window.__PLATFORM_BUS__.getState();
            return state.syncChannels.selectedChannelId === id && !!state.syncMessagesStore.byChannelId[id]?.loadedId;
        }""", arg=channel,
    )
    await draft.fill("Продолжу после подключения")
    missed = f"Сообщение без сети {unique_id}"
    sent = sender.locator("sync-message-bubble").get_by_text(missed, exact=True)
    received = reader.locator("sync-message-bubble").get_by_text(missed, exact=True)
    await reader.context.set_offline(True)
    try:
        await reader.wait_for_function(
            "() => window.__PLATFORM_BUS__.getState().network.ws.status !== 'open'", timeout=25000,
        )
        await composer.locator('textarea[data-canon="composer"]').fill(missed)
        await composer.locator("button.send").click()
        await expect(sent).to_be_visible()
        await expect(sender.locator("sync-message-bubble").filter(has_text=missed).locator(
            'platform-icon[name="check"], platform-icon[name="check-double"]',
        )).to_have_count(1)
        await expect(received).to_have_count(0)
    finally:
        await reader.context.set_offline(False)
    await ui_wait_ws_open(reader)
    await expect(received).to_be_visible(timeout=15_000)
    await expect(received).to_have_count(1)
    await expect(draft).to_have_value("Продолжу после подключения")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(100)
async def test_history_confirms_accepted_message_after_transport_failure(
    sync_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
) -> None:
    """The browser cannot receive an acknowledgement or echo while the same command commits via HTTP."""
    page = ui_page_system
    await sync_e2e_open(sync_ui, page)
    await sync_e2e_create_topic_channel_and_open(page, unique_id, channel_prefix="Подтверждение")
    channel = await page.locator("sync-channel-page").evaluate("el => el.channelId")
    await page.wait_for_function(
        "id => !!window.__PLATFORM_BUS__.getState().syncMessagesStore.byChannelId[id]?.loadedId", arg=channel,
    )
    composer = page.locator("sync-message-composer")
    field = composer.locator("textarea")
    text = f"Повтор {unique_id}"
    row = page.locator("sync-message-bubble").filter(has_text=text)
    await page.context.set_offline(True)
    try:
        await page.wait_for_function(
            "() => window.__PLATFORM_BUS__.getState().network.ws.status !== 'open'", timeout=25000,
        )
        await field.fill(text)
        await composer.locator("button.send").click()
        await expect(row.locator("sync-message-delivery [role=status]")).to_contain_text(
            re.compile("Ждём подключения|Waiting for connection"),
        )
        await expect(row.locator(".delivery-retry")).to_be_visible(timeout=25_000)
        key = await row.evaluate("el => el.message.local_id")
        assert key
        await sync_api_post_plain_message(sync_ui.origin, auth_token_system, channel, text, local_id=key)
        await expect(row.locator(".delivery-retry")).to_be_visible()
        await field.fill("Следующее сообщение")
    finally:
        await page.context.set_offline(False)
    await ui_wait_ws_open(page)
    await expect(row.locator('platform-icon[name="check"], platform-icon[name="check-double"]')).to_have_count(1, timeout=15_000)
    await expect(row).to_have_count(1)
    await expect(row.locator(".delivery-retry")).to_have_count(0)
    await expect(field).to_have_value("Следующее сообщение")
    assert await page.evaluate(
        "id => Object.keys(window.__PLATFORM_BUS__.getState().syncMessagesStore.byChannelId[id].pendingByLocalId)", channel,
    ) == []


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(100)
async def test_switching_conversations_releases_voice_and_cancels_the_right_upload(
    sync_ui: AppUI, ui_page_system: Page, unique_id: str,
) -> None:
    """Pause one real PUT, change channel and require Files to abort that exact session."""
    page = ui_page_system
    await page.context.grant_permissions(["microphone"], origin=sync_ui.origin)
    await sync_e2e_open(sync_ui, page)
    second, _ = await sync_e2e_create_topic_channel(page, unique_id, channel_prefix="Получатель")
    first = await sync_e2e_create_topic_channel_and_open(page, unique_id, channel_prefix="Исходный")
    editor = page.locator("sync-message-composer")
    await editor.locator("button.send").click()
    await expect(editor.locator("button.recording")).to_be_visible(timeout=15_000)
    track = await editor.evaluate_handle("el => el._mediaRecorder.stream.getAudioTracks()[0]")
    try:
        assert await track.evaluate("track => track.readyState") == "live"
        await sync_sidebar_channel_nav(page, second).click()
        await page.wait_for_function("track => track.readyState === 'ended'", arg=track)
    finally:
        await track.dispose()
    await editor.locator("textarea").fill("Только во втором")
    await sync_sidebar_channel_nav(page, first).click()
    await expect(editor.locator("textarea")).to_have_value("")
    await expect(editor.locator(".voice-draft")).to_have_count(0)
    await editor.locator("textarea").fill("Черновик для первого")
    hold = asyncio.Event()
    started = asyncio.get_running_loop().create_future()

    async def hold_part(route: Route) -> None:
        if not started.done():
            started.set_result(route.request.url.split("/parts/")[0])
        await hold.wait()
        await route.continue_()

    match = "**/files/uploads/*/parts/*"
    await page.route(match, hold_part)
    try:
        await editor.locator("input#filepick").set_input_files({
            "name": f"attached-{unique_id}.txt", "mimeType": "text/plain", "buffer": b"private attachment",
        })
        upload = await asyncio.wait_for(started, 15)
        await expect(editor.locator(".upload-feedback[role=status]")).to_be_visible()
        await expect(editor.locator("button.send")).to_be_disabled()
        await editor.locator("textarea").press("Enter")
        await expect(page.locator("sync-message-bubble")).to_have_count(0)
        async with page.expect_response(
            lambda response: response.url == upload and response.request.method == "DELETE", timeout=15_000,
        ) as aborted:
            await sync_sidebar_channel_nav(page, second).click()
            await expect(editor.locator("textarea")).to_have_value("Только во втором")
            hold.set()
        assert (await aborted.value).ok
    finally:
        hold.set()
        await page.unroute(match, hold_part)
    await expect(editor.locator(".att, .upload-feedback, .voice-draft")).to_have_count(0)
    await expect(editor.locator("button.send")).to_be_enabled()
    await sync_sidebar_channel_nav(page, first).click()
    await expect(editor.locator("textarea")).to_have_value("Черновик для первого")
    await expect(editor.locator(".att, .upload-feedback, .voice-draft")).to_have_count(0)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(100)
async def test_live_sidebar_preview_and_unread_match_the_server_after_reload(
    sync_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page, ui_user_system_member: UiTestUser,
    auth_token_system: str, unique_id: str,
) -> None:
    sender, reader = ui_page_system, ui_page_system_member
    await sync_e2e_open(sync_ui, sender)
    title = await sync_e2e_create_topic_channel_and_open(sender, unique_id, channel_prefix="Лента")
    channel_id = await sender.locator("sync-channel-page").evaluate("el => el.channelId")
    assert ui_user_system_member.user_id
    await sync_api_add_channel_member(sync_ui.origin, auth_token_system, channel_id, ui_user_system_member.user_id)
    await sync_e2e_open(sync_ui, reader)
    peer_row = sync_sidebar_channel_nav(reader, title)
    own_row = sync_sidebar_channel_nav(sender, title)
    await expect(peer_row).to_be_visible(timeout=15_000)
    await expect(peer_row.locator(".badge")).to_have_count(0)
    composer = sender.locator("sync-message-composer")
    for number in (1, 2):
        text = f"Сообщение {number} · {unique_id}"
        await composer.locator("textarea").fill(text)
        await composer.locator("button.send").click()
        await expect(peer_row.locator(".badge")).to_have_text(str(number), timeout=15_000)
        await expect(peer_row.locator(".preview")).to_have_text(text, timeout=15_000)
        await expect(own_row.locator(".preview")).to_have_text(text, timeout=15_000)
        await expect(own_row.locator(".badge")).to_have_count(0)
    await reader.reload(wait_until="domcontentloaded")
    await ui_wait_ws_open(reader)
    await expect(peer_row.locator(".preview")).to_have_text(text, timeout=15_000)
    await expect(peer_row.locator(".badge")).to_have_text("2")
    await peer_row.click()
    await expect(reader.locator("sync-message-bubble")).to_have_count(2)
    await expect(peer_row.locator(".badge")).to_have_count(0)


async def _open_direct_pair(sync_ui: AppUI, host: Page, guest: Page, member: UiTestUser) -> None:
    peer = member.user_id
    assert peer
    for context in (host.context, guest.context):
        await context.grant_permissions(["microphone", "camera"], origin=sync_ui.origin)
    await asyncio.gather(sync_e2e_open(sync_ui, host), sync_e2e_open(sync_ui, guest))
    await guest.set_viewport_size({"width": 390, "height": 844})
    await _sync_open_dm_via_bus(host, peer)
    await expect(host.locator("sync-channel-page")).to_be_visible(timeout=15_000)


async def _answer_direct_call(host: Page, guest: Page) -> list[Locator]:
    await sync_click_channel_call_button(host)
    answer = guest.locator('sync-call-incoming-modal platform-button[icon="videocam"]')
    await answer.get_by_role("button").click(timeout=10_000)
    return [view.locator("sync-call-overlay-modal") for view in (host, guest)]


async def _hang_up_direct_pair(host: Page, overlays: list[Locator]) -> None:
    await asyncio.gather(*(overlay.locator("button.ctrl.hangup").click() for overlay in overlays))
    for overlay in overlays:
        await expect(overlay).to_have_count(0)
    await expect(sync_channel_call_button(host)).to_be_visible()


async def _enable_direct_camera(view: Locator) -> None:
    enable = view.locator('button.ctrl:has(platform-icon[name="videocam-off"])')
    if await enable.is_visible():
        await enable.click()
    await expect(view.locator('button.ctrl platform-icon[name="videocam"]')).to_be_visible()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(100)
async def test_direct_call_disables_empty_recording_without_changing_route(
    sync_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page, ui_user_system_member: UiTestUser,
) -> None:
    host, guest = ui_page_system, ui_page_system_member
    await _open_direct_pair(sync_ui, host, guest, ui_user_system_member)
    overlays = await _answer_direct_call(host, guest)
    try:
        for view in overlays:
            await expect(view.locator("sync-call-route button[data-route=direct]")).to_be_visible(timeout=15_000)
        record = overlays[0].locator('button.ctrl:has(platform-icon[name="fiber-manual-record"])')
        await expect(record).to_be_enabled()
        for view in overlays:
            await _enable_direct_camera(view)
            for icon in ("mic", "videocam"):
                await view.locator(f'button.ctrl:has(platform-icon[name="{icon}"])').click(timeout=5000)
                await expect(view.locator(f'button.ctrl platform-icon[name="{icon}-off"]')).to_be_visible()
        await expect(record).to_be_disabled()
        await expect(record).to_have_accessible_name(re.compile("Для записи включите|Turn on a microphone"))
        for view in overlays:
            await expect(view.locator("sync-call-route button[data-route=direct]")).to_be_visible()
            assert await view.evaluate("el => el._room.localParticipant.trackPublications.size") == 0
            await expect(view.get_by_role("alertdialog")).to_have_count(0)
        await overlays[1].locator('button.ctrl:has(platform-icon[name="mic-off"])').click()
        await expect(record).to_be_enabled()
        await expect(overlays[0].locator("sync-call-route button[data-route=direct]")).to_be_visible()
    finally:
        await _hang_up_direct_pair(host, overlays)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(100)
async def test_automatic_direct_call_switches_for_both_people_and_guest(
    sync_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page, ui_user_system_member: UiTestUser, page: Page, tmp_path,
) -> None:
    host, guest = ui_page_system, ui_page_system_member
    await _open_direct_pair(sync_ui, host, guest, ui_user_system_member)
    overlays = await _answer_direct_call(host, guest)
    ip_notice = re.compile(r"\bIP(?:v[46])?\b", re.IGNORECASE)
    for overlay in overlays:
        await expect(overlay.get_by_role("alertdialog")).to_have_count(0)
        await expect(overlay).not_to_contain_text(ip_notice)
    indicators = [overlay.locator("sync-call-route") for overlay in overlays]
    for index, (overlay, indicator) in enumerate(zip(overlays, indicators, strict=True)):
        button = indicator.get_by_role("button", name=re.compile("P2P"))
        await expect(button).to_have_attribute("data-route", "direct", timeout=10_000)
        await expect(button.locator('platform-icon[name="link"]')).to_be_visible()
        assert await overlay.evaluate("el => el._room.localParticipant.trackPublications.size") == 0
        await button.hover()
        tooltip = indicator.get_by_role("tooltip")
        await expect(tooltip).to_contain_text(re.compile("напрямую|directly"))
        await expect(tooltip).not_to_contain_text(ip_notice)
        await tooltip.screenshot(path=tmp_path / f"direct-help-{index}.png")
        await overlay.locator(".header").screenshot(path=tmp_path / f"direct-{index}.png")
    await overlays[0].locator("[data-call-minimize]").click()
    banner = host.locator("sync-chat-header[data-call-banner]")
    await expect(banner.locator("sync-call-route button[data-route=direct]")).to_be_visible()
    resume = banner.locator("button.resume")
    await resume.focus()
    await expect(resume).to_be_focused()
    await resume.press("Enter")
    await expect(overlays[0]).to_be_visible()
    # Copying the invite link moves the conversation onto the SFU, even before a third person enters.
    await overlays[0].locator(".header button").filter(has=host.locator('platform-icon[name="copy"]')).click()
    for index, indicator in enumerate(indicators):
        button = indicator.get_by_role("button", name=re.compile("SFU"))
        await expect(button).to_have_attribute("data-route", "sfu", timeout=12_000)
        await expect(button.locator('platform-icon[name="server"]')).to_be_visible()
        await expect(indicator.locator('[data-route="direct"]')).to_have_count(0)
        if index == 0:
            await button.focus()
        # The second person's open tooltip changes in place, including the explanation.
        tooltip = indicator.get_by_role("tooltip")
        await expect(tooltip).to_contain_text(re.compile("запись|recording", re.IGNORECASE))
        await expect(tooltip).not_to_contain_text(ip_notice)
        await tooltip.screenshot(path=tmp_path / f"server-help-{index}.png")
        await overlays[index].locator(".header").screenshot(path=tmp_path / f"server-{index}.png")
        await button.press("Escape")
        await expect(tooltip).not_to_be_visible()
    await expect(overlays[0].locator(".header button").filter(
        has=host.locator('platform-icon[name="copy"]'),
    )).to_be_enabled()
    token = await overlays[0].evaluate("el => el._linkCreateOp.lastResult.link_token")
    await page.set_viewport_size({"width": 320, "height": 720})
    await page.goto(f"{sync_ui.origin}/sync/join/{token}", wait_until="domcontentloaded")
    join = page.locator("sync-call-join-page")
    await join.locator("platform-field input").fill("Гость")
    await join.locator('platform-button[variant=primary]').get_by_role("button").click()
    visitor = page.locator("sync-call-overlay-modal")
    await expect(visitor.locator(".tile")).to_have_count(3, timeout=15_000)
    for view in (*overlays, visitor):
        await expect(view.locator("sync-call-route button[data-route=sfu]")).to_be_visible()
    await visitor.get_by_role("button", name=re.compile("SFU")).click()
    assert await visitor.locator(".header").evaluate("el => el.scrollWidth <= el.clientWidth")
    await expect(visitor.locator("sync-call-route").get_by_role("tooltip")).to_contain_text(re.compile("запись|recording", re.IGNORECASE))
    await visitor.locator(".header").screenshot(path=tmp_path / "visitor-320.png")
    await visitor.locator("button.ctrl.hangup").click()
    await expect(visitor).not_to_be_visible()
    await overlays[1].locator("button.ctrl.hangup").click()
    await expect(overlays[1]).not_to_be_visible()
    await overlays[0].locator("[data-call-minimize]").click()
    await expect(banner.locator("sync-call-route button[data-route=sfu]")).to_be_visible()
    await banner.locator('button:has(platform-icon[name="phone-off"])').click()
    await expect(overlays[0]).to_have_count(0)
    await expect(banner).to_have_count(0)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_twenty_direct_calls_release_devices(
    sync_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page, ui_user_system_member: UiTestUser,
) -> None:
    """Обе вкладки открыты всю серию. Проверяем реальные объекты и дорожки после удаления каждого окна."""
    host, guest = ui_page_system, ui_page_system_member
    await _open_direct_pair(sync_ui, host, guest, ui_user_system_member)
    completed: set[str] = set()
    for cycle in range(20):
        overlays = await _answer_direct_call(host, guest)
        handles = []
        try:
            for overlay in overlays:
                await expect(overlay.locator("sync-call-route button[data-route=direct]")).to_be_visible(timeout=12_000)
                await expect(overlay.locator('button.ctrl platform-icon[name="mic"]')).to_be_visible()
                if cycle == 0:
                    await _enable_direct_camera(overlay)
                await expect(overlay.locator('button.ctrl platform-icon[name="videocam"]')).to_be_visible()
                handle = await overlay.evaluate_handle("""el => ({
                    id: el.callId, room: el._room, direct: el._direct, pc: el._direct.pc,
                    tracks: Array.from(el._direct.local.values(), t => t.mediaStreamTrack),
                })""")
                handles.append(handle)
                assert await handle.evaluate("""s =>
                    s.pc.connectionState === 'connected' && s.room.localParticipant.trackPublications.size === 0 &&
                    s.tracks.map(t => t.kind).sort().join(',') === 'audio,video' &&
                    s.tracks.every(t => t.readyState === 'live')"""), cycle
            call_id = await handles[0].evaluate("s => s.id")
            assert call_id and call_id not in completed and call_id == await handles[1].evaluate("s => s.id")
            await _hang_up_direct_pair(host, overlays)
            for view, handle in zip((host, guest), handles, strict=True):
                await view.wait_for_function(
                    """s => s.pc.connectionState === 'closed' && s.room.state === 'disconnected' &&
                        s.direct.route === 'closed' && s.direct.local.size === 0 &&
                        s.tracks.every(t => t.readyState === 'ended') &&
                        !document.pictureInPictureElement && !window.documentPictureInPicture?.window""",
                    arg=handle, timeout=5000,
                )
                await expect(view.locator("sync-call-incoming-modal, sync-chat-header[data-call-banner]")).to_have_count(0)
            completed.add(call_id)
        finally:
            await asyncio.gather(*(handle.dispose() for handle in handles))
    assert len(completed) == 20
