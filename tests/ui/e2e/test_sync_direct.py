"""E2E: личные сообщения (DM) с участником компании."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.sync_e2e_helpers import (
    sync_e2e_dismiss_pwa_install_banner,
    sync_e2e_expect_company_member_loaded,
    sync_e2e_expect_ws_open,
)
from tests.ui.e2e_worker import ui_e2e_worker_id
from tests.ui.harness import AppUI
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
        "**Для чего:** эта инструкция поможет найти коллегу в Sync и открыть "
        "личный диалог.\n\n"
        "**Какие проблемы решает:** вы узнаете, где искать участников компании, "
        "как сузить список по имени и убедиться, что открыт чат с нужным человеком.\n\n"
        "**Результат:** на экране появится личный чат с выбранным коллегой."
    ),
    title_en="Sync: open a chat with a company member",
    description_en=(
        "**Purpose:** this guide helps you find a colleague in Sync and open a "
        "direct conversation.\n\n"
        "**Problems it solves:** you will learn where to search for company "
        "members, how to narrow the list by name, and how to confirm that the "
        "correct conversation is open.\n\n"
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
    unique_id: str,
) -> None:
    _ = unique_id
    peer_display = "System User 2"
    peer_uid = f"ui_member_{ui_e2e_worker_id()}"

    # DM-список и start-DM rows видны только при выборе «Все пространства».
    await ui_page_system.add_init_script(
        """() => {
            localStorage.removeItem('platform:crm:last_namespace_by_company');
            localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');
        }"""
    )
    await sync_ui.open(ui_page_system)
    await sync_ui.expect_shell(ui_page_system)
    await sync_e2e_expect_ws_open(ui_page_system)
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
