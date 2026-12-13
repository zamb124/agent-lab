"""E2E кросс-компанейских сценариев Sync: два реальных пользователя двух компаний в двух браузерах.

Моков нет — обе стороны ходят через живой стек по WS/REST, как в проде:
приглашение по ссылке с whitelist субдоменов, каскадный грант компании без
member-строки, support-канал с ответом команды платформы (system) и негативная
изоляция чужого канала. Скриншоты обеих перспектив — scenario-документация.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Locator, Page, expect

from apps.frontend.di import FrontendDi
from apps.sync.models.channel_member import SyncChannelMember
from core.authz.company_sync import remove_company_member
from core.models.identity_models import Company, User
from core.utils.tokens import get_token_service
from tests.fixtures.auth import set_test_company_member_roles
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.e2e.sync_e2e_helpers import (
    sync_api_find_message_id_with_text,
    sync_api_react_to_message,
    sync_e2e_click_create_channel,
    sync_e2e_click_message_context_item,
    sync_e2e_click_platform_button,
    sync_e2e_dismiss_pwa_install_banner,
    sync_e2e_expect_ws_open,
    sync_e2e_open_message_context_menu,
    sync_e2e_open_with_namespace,
    sync_sidebar_channel_nav,
)
from tests.ui.e2e_worker import ui_e2e_subdomain_company2
from tests.ui.harness import AppUI, ui_e2e_use_lvh_me
from tests.ui.personas import UiTestUser
from tests.ui.scenario_doc import ScenarioRecorder

pytestmark = [pytest.mark.e2e]


# Sync SPA на subdomain-хосте второй компании: token company2 обязан совпадать
# с host-компанией, иначе membership enforcement в AuthMiddleware отвечает 403
# на bootstrap/WS ещё до рендера shell — та же изоляция, что и в проде.
SYNC_UI_COMPANY2 = AppUI(replace(SERVICE_UI_REGISTRY["sync"], subdomain_prefix="company2"))

# 1×1 прозрачный PNG для вложений (канон test_sync_files).
def _visible_png(width: int = 320, height: int = 180) -> bytes:
    """PNG с градиентной заливкой — вложение читается на сценарном скриншоте."""
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b""
    for y in range(height):
        raw += b"\x00" + b"".join(
            bytes((90 + x * 120 // width, 80 + y * 100 // height, 220))
            for x in range(width)
        )
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


async def _open_sync_on_system_company_host(sync_ui: AppUI, page: Page) -> None:
    """Sync shell на host системной компании (system.<base>) — для команды платформы.

    Участник компании system чужой на subdomain-хостах клиентских компаний;
    его родной host — subdomain системной компании, как в проде.
    """
    spec = SERVICE_UI_REGISTRY["sync"]
    host = "system.lvh.me" if ui_e2e_use_lvh_me() else "localhost"
    _ = await page.goto(f"http://{host}:{spec.port}{spec.spa_path}", wait_until="domcontentloaded")
    await sync_ui.expect_shell(page)
    await sync_e2e_dismiss_pwa_install_banner(page)
    await sync_e2e_expect_ws_open(page)
    await expect(page.locator("sync-chat-list")).to_be_visible(timeout=30_000)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


async def _create_channel_and_open(page: Page, channel_name: str) -> None:
    """Создаёт topic-канал через модалку сайдбара и открывает его."""
    await sync_e2e_click_create_channel(page)
    modal = page.locator("sync-channel-create-modal")
    await expect(modal).to_be_visible()
    await modal.locator("input.field-pill-input").first.fill(channel_name)
    await sync_e2e_click_platform_button(modal, "Создать", "Create")
    await expect(sync_sidebar_channel_nav(page, channel_name)).to_be_visible(timeout=30_000)
    await sync_sidebar_channel_nav(page, channel_name).click()
    await expect(page.locator("sync-message-composer")).to_be_visible(timeout=30_000)


async def _send_message(page: Page, text: str) -> None:
    # Главный композитор канала живёт в .body-main; у drawer треда свой composer,
    # он остаётся в DOM даже скрытым — strict mode обязан резолвиться в один элемент.
    composer = page.locator(".body-main sync-message-composer")
    await expect(composer).to_be_visible(timeout=30_000)
    await composer.locator('textarea[data-canon="composer"]').fill(text)
    await composer.locator("button.send").click()
    await expect(
        page.locator("sync-message-bubble").get_by_text(text, exact=True)
    ).to_be_visible(timeout=30_000)


async def _click_context_item_with_retry(page: Page, bubble: "Locator", *labels: str, require_own: bool = True) -> None:
    from playwright.async_api import Error as PlaywrightError

    for _attempt in range(4):
        await sync_e2e_open_message_context_menu(page, bubble, require_own=require_own)
        try:
            await sync_e2e_click_message_context_item(page, *labels)
            return
        except PlaywrightError:
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.3)
    await sync_e2e_open_message_context_menu(page, bubble, require_own=require_own)
    await sync_e2e_click_message_context_item(page, *labels)


async def _expect_message(page: Page, text: str, *, timeout: float = 45_000) -> None:
    await expect(
        page.locator("sync-message-bubble").get_by_text(text, exact=True)
    ).to_be_visible(timeout=timeout)


def _channel_id_from_url(page: Page) -> str:
    match = re.search(r"/sync/c/([^/?]+)", page.url)
    if match is None:
        raise AssertionError(f"URL не канальный: {page.url}")
    return match.group(1)


# ---------------------------------------------------------------------------
# system-агент поддержки: реальный User в компании system + живая FGA-роль
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def system_agent_page(
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]],
    frontend_di: FrontendDi,
    unique_id: str,
) -> AsyncIterator[Page]:
    """Страница участника команды платформы (system) — принимает support-обращения.

    User-строка создаётся по-настоящему: roster-членство без User отравляет
    ensure_system_user_bindings последующих прогонов (см. test_support_channel_e2e).
    Контекст браузера закрывает фабрика; фикстура убирает только строки БД/FGA.
    """
    user_id = f"sys_agent_{unique_id}"
    user = User(
        user_id=user_id,
        name="Агент Поддержки",
        emails=[f"{user_id}@system.test"],
        companies={"system": ["member"]},
        active_company_id="system",
    )
    _ = await User.set(user)
    await set_test_company_member_roles(
        frontend_di.authz_service, company_id="system", user_id=user_id, roles=["member"]
    )
    token = get_token_service().create_token(user_id, company_id="system", roles=["member"])
    page = await ui_authenticated_page_factory(token)
    try:
        yield page
    finally:
        _ = await Company.discard_member("system", user_id)
        await remove_company_member(
            frontend_di.authz_service, company_id="system", user_id=user_id
        )
        db_user = await User.get(user_id)
        if db_user is not None:
            db_user.companies = {
                cid: roles for cid, roles in db_user.companies.items() if cid != "system"
            }
            _ = await User.set(db_user)


# ---------------------------------------------------------------------------
# 1. Приглашение по ссылке: join и двунаправленный диалог
# ---------------------------------------------------------------------------


@pytest.mark.scenario(
    service="sync",
    tag="channels",
    doc_slug="cross-company-invite-join",
    title="Sync: приглашение другой компании в канал по ссылке",
    description=(
        "**Для чего:** обсуждать в одном канале работу с подрядчиком или клиентом "
        "из другой компании.\n\n"
        "**Какие проблемы решает:** не нужно пересылать сообщения внешним участникам "
        "вручную — они пишут прямо в канал, а доступ ограничен whitelist доменов.\n\n"
        "**Результат:** участник другой компании читает и пишет в канале наравне с командой."
    ),
    title_en="Sync: invite another company into a channel by link",
    description_en=(
        "**Purpose:** discuss work with a contractor or client from another company "
        "in one channel.\n\n"
        "**Problems solved:** no manual relaying to external participants — they write "
        "directly in the channel while access stays limited by the domain whitelist.\n\n"
        "**Result:** the other company's member reads and writes in the channel as a peer."
    ),
)
@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_cross_company_invite_join_bidirectional_messaging(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    ui_page_company2: Page,
    unique_id: str,
) -> None:
    channel_name = f"Проект с подрядчиком {unique_id}"
    guest_subdomain = ui_e2e_subdomain_company2()

    # ── Сторона A: канал + приглашение с whitelist ──
    _ = await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="xcinv")
    await _create_channel_and_open(ui_page_system, channel_name)
    await scenario.step(
        "Канал создан в вашей компании",
        ui_page_system,
        label_en="Channel created in your company",
        details="Создайте тематический канал для совместной работы — он станет общим пространством с внешней командой.",
        details_en="Create a topic channel for the joint work — it becomes the shared space with the external team.",
        screenshot_name="channel-created",
        focus=ui_page_system.locator("sync-sidebar"),
    )

    header = ui_page_system.locator("sync-chat-header")
    settings_btn = header.locator('button[title="Настройки"]').or_(
        header.locator('button[title="Settings"]')
    )
    await settings_btn.first.click()
    edit = ui_page_system.locator("sync-channel-edit-modal")
    await expect(edit).to_be_visible()
    invite_switch = edit.get_by_role("switch", name="Ссылка-приглашение активна").or_(
        edit.get_by_role("switch", name="Invite link is active")
    )
    await expect(invite_switch).to_be_enabled(timeout=15_000)
    if not await invite_switch.is_checked():
        await invite_switch.click()
    await expect(edit.locator(".invite-url-text")).to_be_visible(timeout=30_000)

    whitelist_field = edit.get_by_role(
        "textbox", name=re.compile("Разрешённые компании|Allowed companies")
    )
    await whitelist_field.fill(guest_subdomain)
    await whitelist_field.blur()
    await expect(whitelist_field).to_have_value(guest_subdomain)
    await expect(edit.locator(".invite-url-text")).to_be_visible()
    invite_url = (await edit.locator(".invite-url-text").inner_text()).strip()
    assert invite_url != "", "join_url обязан появиться после включения приглашения"
    await scenario.step(
        "Включите приглашение и укажите домен компании",
        ui_page_system,
        label_en="Enable the invite and set the company domain",
        details=(
            "В настройках канала включите приглашение по ссылке и впишите домен компании-партнёра "
            "в список разрешённых компаний. Сохраните настройки перед отправкой ссылки партнёру."
        ),
        details_en=(
            "In channel settings enable the invite link and put the partner company domain "
            "in the allowed companies list. Save the settings before sharing the link."
        ),
        screenshot_name="invite-enabled-whitelist",
        focus=edit,
    )
    # Канон закрытия edit-модалки — кнопка «Сохранить» (test_sync_channel_edit):
    # Escape оставляет confirm-discard, который перехватывает клики композитора.
    await sync_e2e_click_platform_button(edit.locator(".form-actions"), "Сохранить", "Save")
    await expect(edit).to_be_hidden(timeout=30_000)

    # ── Сторона B: переход по ссылке, preview, join ──
    _ = await ui_page_company2.goto(invite_url, wait_until="domcontentloaded")
    join_page = ui_page_company2.locator("sync-join-channel-page")
    await expect(join_page).to_be_visible(timeout=30_000)
    await expect(join_page.get_by_text(channel_name)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Партнёр открывает ссылку и видит канал",
        ui_page_company2,
        label_en="Partner opens the link and sees the channel",
        details="По ссылке открывается карточка приглашения с названием канала и компании — партнёр уверен, куда присоединяется.",
        details_en="The link opens an invite card with the channel and company names — the partner is sure what they join.",
        screenshot_name="partner-join-preview",
        focus=join_page,
    )

    await sync_e2e_click_platform_button(join_page, "Вступить", "Join")
    await expect(ui_page_company2.locator("sync-message-composer")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Партнёр в канале — композитор доступен",
        ui_page_company2,
        label_en="Partner is in — composer available",
        details="После присоединения открывается сам канал: партнёр сразу может читать историю и писать сообщения.",
        details_en="After joining the channel itself opens: the partner can immediately read history and write messages.",
        screenshot_name="partner-inside-channel",
        focus=None,
    )

    # ── Двунаправленный диалог ──
    text_b = f"Здравствуйте, это команда подрядчика {unique_id}"
    await _send_message(ui_page_company2, text_b)
    await _expect_message(ui_page_system, text_b)
    await scenario.step(
        "Сообщение партнёра дошло до вашей команды",
        ui_page_system,
        label_en="Partner message reaches your team",
        details="Сообщение внешнего участника появляется в канале в реальном времени — команда видит его без обновления страницы.",
        details_en="The external member's message appears in the channel in real time — the team sees it without reloading.",
        screenshot_name="partner-message-in-team-view",
        focus=None,
    )

    text_a = f"Приветствуем в общем канале {unique_id}"
    await _send_message(ui_page_system, text_a)
    await _expect_message(ui_page_company2, text_a)
    await scenario.step(
        "Ответ команды виден партнёру",
        ui_page_company2,
        label_en="Team reply visible to the partner",
        details=(
            "**Демонстрация результата.** Диалог идёт в обе стороны в одном канале — "
            "внешняя команда работает как часть обсуждения.\n\n"
            "**Итог.** Вы умеете приглашать другую компанию в канал по ссылке с whitelist доменов."
        ),
        details_en=(
            "**Result demonstration.** The dialogue flows both ways in one channel — "
            "the external team works as part of the discussion.\n\n"
            "**Summary.** You can invite another company into a channel with a domain-whitelisted link."
        ),
        screenshot_name="bidirectional-dialogue-complete",
        focus=None,
    )


# ---------------------------------------------------------------------------
# 2. Каскадный грант: канал в инбоксе другой компании без приглашения
# ---------------------------------------------------------------------------


@pytest.mark.scenario(
    service="sync",
    tag="channels",
    doc_slug="cross-company-cascade-grant",
    title="Sync: общий канал двух компаний через грант доступа",
    description=(
        "**Для чего:** постоянный общий канал с партнёрской компанией — без рассылки "
        "приглашений каждому участнику.\n\n"
        "**Какие проблемы решает:** все сотрудники партнёрской компании видят канал "
        "в своём списке чатов автоматически, вступать по ссылке не нужно.\n\n"
        "**Результат:** канал живёт в инбоксах обеих компаний, переписка идёт в обе стороны."
    ),
    title_en="Sync: shared channel of two companies via access grant",
    description_en=(
        "**Purpose:** a permanent shared channel with a partner company — no per-member "
        "invite distribution.\n\n"
        "**Problems solved:** every member of the partner company sees the channel in "
        "their chat list automatically — no link joining needed.\n\n"
        "**Result:** the channel lives in both companies' inboxes, messaging flows both ways."
    ),
)
@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_cascade_grant_cross_company_inbox_messaging(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    ui_page_company2: Page,
    ui_user_company2: UiTestUser,
    unique_id: str,
) -> None:
    channel_name = f"Общий канал компаний {unique_id}"

    # ── Сторона A: канал, грант компании B через реальный REST ──
    _ = await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="xccasc")
    await _create_channel_and_open(ui_page_system, channel_name)
    channel_id = _channel_id_from_url(ui_page_system)

    grant = await ui_page_system.context.request.put(
        f"{sync_ui.origin}/sync/api/v1/channels/{channel_id}/company-grants",
        data={"subdomains": [ui_e2e_subdomain_company2()]},
    )
    assert grant.status == 200, await grant.text()
    await scenario.step(
        "Каналу выдан грант доступа партнёрской компании",
        ui_page_system,
        label_en="Channel granted to the partner company",
        details="Администратор выдаёт каналу грант на домен партнёрской компании — с этого момента все её сотрудники видят канал автоматически.",
        details_en="The administrator grants the channel to the partner company domain — from now on all its members see the channel automatically.",
        screenshot_name="grant-issued-channel-open",
        focus=None,
    )

    # ── Сторона B: канал уже в инбоксе без вступления ──
    _ = await sync_e2e_open_with_namespace(SYNC_UI_COMPANY2, ui_page_company2, unique_id, suffix="xccasc")
    await expect(sync_sidebar_channel_nav(ui_page_company2, channel_name)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Канал виден в списке чатов партнёрской компании",
        ui_page_company2,
        label_en="Channel visible in the partner company chat list",
        details="У участника партнёрской компании общий канал просто есть в боковой панели — без приглашения, вступления и каких-либо действий.",
        details_en="The shared channel is simply present in the partner member's sidebar — no invite, joining or any action needed.",
        screenshot_name="channel-in-partner-inbox",
        focus=ui_page_company2.locator("sync-sidebar"),
    )

    # Инвариант ядра: доступ чисто каскадный, member-строки нет.
    assert ui_user_company2.user_id is not None
    assert await SyncChannelMember.find_membership(channel_id, ui_user_company2.user_id) is None, (
        "каскадный доступ обязан работать без member-строки"
    )

    await sync_sidebar_channel_nav(ui_page_company2, channel_name).click()
    await expect(ui_page_company2.locator("sync-message-composer")).to_be_visible(timeout=30_000)

    text_b = f"Партнёрская команда на связи {unique_id}"
    await _send_message(ui_page_company2, text_b)
    await _expect_message(ui_page_system, text_b)
    await scenario.step(
        "Проверьте сообщение партнёра",
        ui_page_system,
        screenshot_name="partner-first-message",
        focus=ui_page_system.locator("sync-message-bubble").filter(has_text=text_b).first,
        label_en="Check the partner’s message",
        details="Попросите партнёра написать в канал. Первое сообщение появится у вашей команды в общей ленте.",
        details_en="Ask the partner to write in the channel. The first message appears in your team’s shared feed.",
    )

    text_a = f"Принято, работаем вместе {unique_id}"
    await _send_message(ui_page_system, text_a)
    await _expect_message(ui_page_company2, text_a)
    await scenario.step(
        "Переписка двух компаний в одном канале",
        ui_page_company2,
        label_en="Two companies messaging in one channel",
        details=(
            "**Демонстрация результата.** Сообщения ходят в обе стороны: партнёр пишет — команда видит, команда отвечает — партнёр видит.\n\n"
            "**Итог.** Грант компании открывает постоянный общий канал без приглашений."
        ),
        details_en=(
            "**Result demonstration.** Messages flow both ways: the partner writes — the team sees it, the team replies — the partner sees it.\n\n"
            "**Summary.** A company grant opens a permanent shared channel without invites."
        ),
        screenshot_name="cascade-dialogue-both-ways",
        focus=None,
    )


# ---------------------------------------------------------------------------
# 3. Support: пользователь пишет — команда платформы (system) отвечает
# ---------------------------------------------------------------------------


@pytest.mark.scenario(
    service="sync",
    tag="chat",
    doc_slug="support-channel-platform-team-reply",
    title="Sync: обращение в поддержку платформы из чата",
    description=(
        "**Для чего:** задать вопрос команде платформы прямо из рабочего чата.\n\n"
        "**Какие проблемы решает:** не нужно искать почту поддержки — диалог идёт "
        "в привычном интерфейсе сообщений, ответ приходит в тот же канал.\n\n"
        "**Результат:** поддержка отвечает в канале обращения, переписка сохраняется."
    ),
    title_en="Sync: reach platform support from chat",
    description_en=(
        "**Purpose:** ask the platform team a question right from the working chat.\n\n"
        "**Problems solved:** no searching for a support mailbox — the conversation happens "
        "in the familiar messaging interface, the reply arrives in the same channel.\n\n"
        "**Result:** support answers in the request channel, the history is preserved."
    ),
)
@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_support_channel_system_agent_replies(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    system_agent_page: Page,
    unique_id: str,
) -> None:
    # ── Пользователь: меню → Поддержка → новая вкладка с каналом ──
    _ = await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="xcsup")
    # Канон user-menu (test_frontend_doc_console): внутренняя button.user-button,
    # пункт — точный data-menu-action, а не текстовый поиск по label.
    user_btn = ui_page_system.locator("sync-sidebar platform-user button.user-button").first
    await expect(user_btn).to_be_visible(timeout=30_000)
    await user_btn.click()
    menu = ui_page_system.locator("sync-sidebar platform-user .user-menu").first
    await expect(menu).to_be_visible(timeout=30_000)
    support_item = menu.locator("[data-menu-action='support']")
    await expect(support_item).to_be_visible(timeout=15_000)
    async with ui_page_system.context.expect_page() as support_tab_event:
        await support_item.click()
    support_page = await support_tab_event.value
    await support_page.wait_for_load_state("domcontentloaded")
    await expect(support_page.locator("sync-message-composer")).to_be_visible(timeout=45_000)
    await scenario.step(
        "Откройте поддержку из меню пользователя",
        support_page,
        label_en="Open support from the user menu",
        details="В меню пользователя выберите «Поддержка» — в соседней вкладке откроется личный канал с командой платформы.",
        details_en="Choose Support in the user menu — your personal channel with the platform team opens in a new tab.",
        screenshot_name="support-channel-opened",
        focus=None,
    )

    question = f"Как подключить внешнюю компанию к каналу? {unique_id}"
    await _send_message(support_page, question)
    await scenario.step(
        "Напишите вопрос в канал поддержки",
        support_page,
        label_en="Write your question to the support channel",
        details="Сообщение уходит команде платформы — отвечают в этом же канале, история сохраняется.",
        details_en="The message goes to the platform team — they answer in the same channel, the history is preserved.",
        screenshot_name="support-question-sent",
        focus=None,
    )

    # ── Агент system: deep-link в канал клиента, читает и отвечает ──
    # Deep-link — реальный пользовательский путь (ссылка на канал из уведомления);
    # инбокс-клик неоднозначен: «Поддержка» — канал с одним именем у каждой компании.
    await _open_sync_on_system_company_host(sync_ui, system_agent_page)
    support_channel_id = _channel_id_from_url(support_page)
    spec = SERVICE_UI_REGISTRY["sync"]
    agent_host = "system.lvh.me" if ui_e2e_use_lvh_me() else "localhost"
    _ = await system_agent_page.goto(
        f"http://{agent_host}:{spec.port}/sync/c/{support_channel_id}",
        wait_until="domcontentloaded",
    )
    await expect(system_agent_page.locator("sync-message-composer")).to_be_visible(timeout=45_000)
    await _expect_message(system_agent_page, question)
    await scenario.step(
        "Команда платформы видит обращение",
        system_agent_page,
        label_en="Platform team sees the request",
        details="Обращение появляется в списке чатов команды поддержки — агент открывает канал и читает вопрос.",
        details_en="The request appears in the support team chat list — the agent opens the channel and reads the question.",
        screenshot_name="agent-sees-request",
        focus=None,
    )

    answer = f"Включите приглашение в настройках канала — инструкция внутри {unique_id}"
    await _send_message(system_agent_page, answer)
    await scenario.step(
        "Агент отвечает в канале обращения",
        system_agent_page,
        label_en="Agent answers in the request channel",
        details="Ответ пишется прямо в канал обращения — пользователь получит его мгновенно.",
        details_en="The answer is written right in the request channel — the user receives it instantly.",
        screenshot_name="agent-answer-sent",
        focus=None,
    )

    await _expect_message(support_page, answer)
    await scenario.step(
        "Ответ поддержки получен",
        support_page,
        label_en="Support reply received",
        details=(
            "**Демонстрация результата.** Ответ команды платформы появляется в канале в реальном времени.\n\n"
            "**Итог.** Поддержка доступна прямо из чата — без почты и внешних систем."
        ),
        details_en=(
            "**Result demonstration.** The platform team reply appears in the channel in real time.\n\n"
            "**Summary.** Support is reachable right from chat — no email or external systems."
        ),
        screenshot_name="support-reply-received",
        focus=None,
    )
    await support_page.close()


# ---------------------------------------------------------------------------
# 4. Негативная изоляция: чужой канал невидим и недоступен без гранта
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_cross_company_channel_invisible_and_inaccessible_without_grant(
    sync_ui: AppUI,
    ui_page_system: Page,
    ui_page_company2: Page,
    unique_id: str,
) -> None:
    """Без гранта и приглашения канал компании A не существует для компании B:
    ни в инбоксе, ни по прямой ссылке — изоляция tenant на UI-границе."""
    channel_name = f"Закрытый канал {unique_id}"
    _ = await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix="xcdeny")
    await _create_channel_and_open(ui_page_system, channel_name)
    channel_id = _channel_id_from_url(ui_page_system)

    _ = await sync_e2e_open_with_namespace(SYNC_UI_COMPANY2, ui_page_company2, unique_id, suffix="xcdeny")
    # Инбокс посторонней компании канала не содержит.
    await ui_page_company2.wait_for_timeout(2_000)
    assert await sync_sidebar_channel_nav(ui_page_company2, channel_name).count() == 0, (
        "чужой канал обязан быть невидим в инбоксе без гранта"
    )

    # Прямая навигация по id не открывает чат: композитор не появляется.
    _ = await ui_page_company2.goto(
        f"{sync_ui.origin}/sync/c/{channel_id}", wait_until="domcontentloaded"
    )
    await ui_page_company2.wait_for_load_state("networkidle")
    assert await ui_page_company2.locator("sync-message-bubble").count() == 0, (
        "чужой канал не должен отдавать сообщения постороннему"
    )


# ---------------------------------------------------------------------------
# 5-6. Полная совместная работа: вложения+реакции и треды+редактирование
# ---------------------------------------------------------------------------


async def _seed_shared_channel(
    sync_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    *,
    suffix: str,
    channel_name: str,
) -> str:
    """Канал компании A с грантом компании B, открытый в браузере A.

    Сетап компактный: A создаёт канал через модалку, грант — реальный REST.
    Сторону B открывает `_open_shared_channel_company2`. Возвращает channel_id.
    """
    _ = await sync_e2e_open_with_namespace(sync_ui, ui_page_system, unique_id, suffix=suffix)
    await _create_channel_and_open(ui_page_system, channel_name)
    channel_id = _channel_id_from_url(ui_page_system)
    grant = await ui_page_system.context.request.put(
        f"{sync_ui.origin}/sync/api/v1/channels/{channel_id}/company-grants",
        data={"subdomains": [ui_e2e_subdomain_company2()]},
    )
    assert grant.status == 200, await grant.text()
    return channel_id


async def _open_shared_channel_company2(
    ui_page_company2: Page, channel_name: str, unique_id: str, *, suffix: str
) -> None:
    _ = await sync_e2e_open_with_namespace(SYNC_UI_COMPANY2, ui_page_company2, unique_id, suffix=suffix)
    await sync_sidebar_channel_nav(ui_page_company2, channel_name).click()
    await expect(ui_page_company2.locator("sync-message-composer")).to_be_visible(timeout=30_000)


@pytest.mark.scenario(
    service="sync",
    tag="channels",
    doc_slug="cross-company-collaboration-files",
    title="Sync: файлы и реакции в общем канале двух компаний",
    description=(
        "**Для чего:** обмениваться макетами и документами с партнёрской компанией "
        "и давать обратную связь реакциями.\n\n"
        "**Какие проблемы решает:** внешняя команда видит вложения с превью прямо "
        "в ленте — не нужны файлообменники и почта.\n\n"
        "**Результат:** файлы и реакции проходят через границу компаний как внутри одной команды."
    ),
    title_en="Sync: files and reactions in a two-company shared channel",
    description_en=(
        "**Purpose:** share mockups and documents with the partner company "
        "and give feedback with reactions.\n\n"
        "**Problems solved:** the external team sees attachments with inline previews "
        "— no file-sharing services or email needed.\n\n"
        "**Result:** files and reactions cross the company boundary as within one team."
    ),
)
@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_cross_company_attachments_and_reactions(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    ui_page_company2: Page,
    auth_token_system: str,
    unique_id: str,
    tmp_path: Path,
) -> None:
    channel_name = f"Файлы с партнёрами {unique_id}"
    channel_id = await _seed_shared_channel(
        sync_ui, ui_page_system, unique_id, suffix="xcfil", channel_name=channel_name
    )

    # ── A: сообщение с изображением ──
    png_path = tmp_path / "mockup.png"
    _ = png_path.write_bytes(_visible_png())
    composer = ui_page_system.locator("sync-message-composer")
    file_input = composer.locator("input#photopick")
    await expect(file_input).to_be_attached()
    await file_input.set_input_files(str(png_path))
    attachment = composer.locator(".att").filter(has_text="mockup.png")
    await expect(attachment).to_be_visible(timeout=30_000)
    caption = f"Макет экрана {unique_id}"
    await composer.locator('textarea[data-canon="composer"]').fill(caption)
    await scenario.step(
        "Прикрепите макет",
        ui_page_system,
        screenshot_name="attach-mockup",
        focus=attachment,
        label_en="Attach the mockup",
        details="Выберите изображение, проверьте имя файла и добавьте подпись.",
        details_en="Select the image, check the file name and add a caption.",
    )
    await composer.locator("button.send").click()
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(caption, exact=True)
    ).to_be_visible(timeout=60_000)
    await scenario.step(
        "Проверьте отправленный файл",
        ui_page_system,
        screenshot_name="sent-mockup",
        focus=ui_page_system.locator("sync-message-bubble").filter(has_text=caption).first,
        label_en="Check the sent file",
        details="После отправки найдите сообщение с подписью в общем канале.",
        details_en="After sending, find the captioned message in the shared channel.",
    )

    # ── B: видит превью изображения в ленте ──
    await _open_shared_channel_company2(ui_page_company2, channel_name, unique_id, suffix="xcfil")
    await expect(
        ui_page_company2.locator("sync-message-bubble").locator(".image-wrap img").first
    ).to_be_visible(timeout=30_000)
    await scenario.step(
        "Партнёр видит вложение в общем канале",
        ui_page_company2,
        label_en="Partner sees the attachment in the shared channel",
        details="Изображение, отправленное вашей командой, открывается у партнёра с превью прямо в ленте — файлы проходят через границу компаний.",
        details_en="The image your team sent renders for the partner with an inline preview — files cross the company boundary.",
        screenshot_name="partner-sees-attachment",
        focus=None,
    )

    # ── B: своё сообщение → A ставит реакцию → B видит её у себя ──
    own_text = f"Макет получен партнёром {unique_id}"
    await _send_message(ui_page_company2, own_text)
    message_id = await sync_api_find_message_id_with_text(
        sync_ui.origin, auth_token_system, channel_id, own_text
    )
    await sync_api_react_to_message(sync_ui.origin, auth_token_system, channel_id, message_id, "👍")
    await expect(
        ui_page_company2.locator("sync-message-bubble .reaction").first
    ).to_be_visible(timeout=30_000)
    await scenario.step(
        "Реакция вашей команды видна партнёру",
        ui_page_company2,
        label_en="Your team reaction is visible to the partner",
        details=(
            "**Демонстрация результата.** Реакция, поставленная участником вашей компании, мгновенно появляется у партнёра под его сообщением.\n\n"
            "**Итог.** Вложения и реакции работают с внешней компанией как внутри своей."
        ),
        details_en=(
            "**Result demonstration.** A reaction placed by your company member instantly appears for the partner under their message.\n\n"
            "**Summary.** Attachments and reactions work with an external company as within your own."
        ),
        screenshot_name="partner-sees-reaction",
        focus=None,
    )


@pytest.mark.scenario(
    service="sync",
    tag="channels",
    doc_slug="cross-company-collaboration-threads",
    title="Sync: треды и правки сообщений в общем канале двух компаний",
    description=(
        "**Для чего:** обсуждать детали с партнёрской компанией в тредах "
        "и исправлять сообщения без потери контекста.\n\n"
        "**Какие проблемы решает:** детальные обсуждения не засоряют основную ленту, "
        "а правки видны обеим сторонам мгновенно.\n\n"
        "**Результат:** треды и редактирование работают через границу компаний в реальном времени."
    ),
    title_en="Sync: threads and message edits in a two-company shared channel",
    description_en=(
        "**Purpose:** discuss details with the partner company in threads "
        "and edit messages without losing context.\n\n"
        "**Problems solved:** detailed discussions do not clutter the main feed, "
        "and edits are visible to both sides instantly.\n\n"
        "**Result:** threads and editing work across the company boundary in real time."
    ),
)
@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_cross_company_threads_and_editing(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_system: Page,
    ui_page_company2: Page,
    unique_id: str,
) -> None:
    channel_name = f"Треды с партнёрами {unique_id}"
    _ = await _seed_shared_channel(
        sync_ui, ui_page_system, unique_id, suffix="xcthr", channel_name=channel_name
    )

    # ── A: корневое сообщение для треда ──
    root_text = f"Обсудим детали в треде {unique_id}"
    await _send_message(ui_page_system, root_text)

    # ── B: открывает канал, открывает тред на сообщении A, отвечает ──
    await _open_shared_channel_company2(ui_page_company2, channel_name, unique_id, suffix="xcthr")
    root_bubble_b = ui_page_company2.locator("sync-message-bubble").filter(has_text=root_text)
    await expect(root_bubble_b).to_be_visible(timeout=45_000)
    await scenario.step(
        "Выберите сообщение для обсуждения",
        ui_page_company2,
        screenshot_name="thread-root",
        focus=root_bubble_b,
        label_en="Choose a message to discuss",
        details="В общем канале откройте меню сообщения и выберите «Открыть тред».",
        details_en="Open the message menu in the shared channel and choose Open thread.",
    )
    await _click_context_item_with_retry(ui_page_company2, root_bubble_b, "Открыть тред", "Open thread", require_own=False)
    drawer_b = ui_page_company2.locator("sync-thread-drawer")
    await expect(drawer_b).to_have_attribute("open", "", timeout=15_000)
    # sync/thread/created открывает тред у обеих сторон. Повторное
    # «Открыть тред» на корневом сообщении создаёт другую пустую ветку.
    drawer_a = ui_page_system.locator("sync-thread-drawer")
    await expect(drawer_a).to_have_attribute("open", "", timeout=30_000)
    thread_id = await drawer_b.locator("sync-message-list").evaluate("el => el.threadId")
    assert thread_id
    await expect(drawer_a.locator("sync-message-list")).to_have_js_property("threadId", thread_id)
    reply_text = f"Детали от партнёра {unique_id}"
    thread_composer = drawer_b.locator("sync-message-composer")
    await thread_composer.locator('textarea[data-canon="composer"]').fill(reply_text)
    await thread_composer.locator("button.send").click()
    await expect(
        drawer_b.locator("sync-message-bubble").get_by_text(reply_text, exact=True)
    ).to_be_visible(timeout=30_000)
    await scenario.step(
        "Партнёр отвечает в треде сообщения вашей команды",
        ui_page_company2,
        label_en="Partner replies in the thread of your team message",
        details="Тред открывается на любом сообщении канала — партнёр обсуждает детали, не засоряя основную ленту.",
        details_en="A thread opens on any channel message — the partner discusses details without cluttering the main feed.",
        screenshot_name="partner-thread-reply",
        focus=drawer_b,
    )
    await drawer_b.locator("button.close").click()
    await expect(drawer_b).to_be_hidden(timeout=15_000)

    # ── A: видит ответ в том же треде без перезагрузки ──
    await expect(
        drawer_a.locator("sync-message-bubble").get_by_text(reply_text, exact=True)
    ).to_be_visible(timeout=30_000)
    await scenario.step(
        "Ответ партнёра виден в треде у вашей команды",
        ui_page_system,
        label_en="Partner reply visible in the thread for your team",
        details="Обсуждение в треде идёт через границу компаний в реальном времени — ваша команда видит ответ без обновления страницы.",
        details_en="Thread discussion crosses the company boundary in real time — your team sees the reply without reloading.",
        screenshot_name="team-sees-partner-thread-reply",
        focus=drawer_a,
    )
    await drawer_a.locator("button.close").click()
    await expect(drawer_a).to_be_hidden(timeout=15_000)

    # ── B: редактирует своё сообщение → правка видна команде A ──
    own_text = f"Черновик от партнёра {unique_id}"
    edited_text = f"Финальная версия от партнёра {unique_id}"
    await _send_message(ui_page_company2, own_text)
    own_bubble = ui_page_company2.locator("sync-message-bubble").filter(has_text=own_text)
    await expect(own_bubble).to_be_visible(timeout=30_000)
    await _click_context_item_with_retry(ui_page_company2, own_bubble, "Редактировать", "Edit")
    b_composer = ui_page_company2.locator(".body-main sync-message-composer")
    await b_composer.locator('textarea[data-canon="composer"]').fill(edited_text)
    await b_composer.locator("button.send").click()
    await expect(
        ui_page_company2.locator("sync-message-bubble").get_by_text(edited_text, exact=True)
    ).to_be_visible(timeout=30_000)
    await _expect_message(ui_page_system, edited_text)
    await scenario.step(
        "Правка партнёра видна вашей команде",
        ui_page_system,
        label_en="Partner edit visible to your team",
        details=(
            "**Демонстрация результата.** Отредактированное сообщение обновляется у вашей команды в реальном времени.\n\n"
            "**Итог.** Треды и правки работают с внешней компанией как внутри своей."
        ),
        details_en=(
            "**Result demonstration.** The edited message updates for your team in real time.\n\n"
            "**Summary.** Threads and edits work with an external company as within your own."
        ),
        screenshot_name="team-sees-partner-edit",
        focus=None,
    )
