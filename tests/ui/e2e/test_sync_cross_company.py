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
from apps.worktracker.di import WorktrackerDi
from core.authz.company_sync import remove_company_member
from core.models.identity_models import Company, User
from core.utils.tokens import get_token_service
from core.worktracker.models import UserActor
from tests.fixtures.auth import set_test_company_member_roles
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.e2e.sync_e2e_helpers import (
    sync_api_find_message_id_with_text,
    sync_api_react_to_message,
    sync_e2e_click_create_channel,
    sync_e2e_click_message_context_item,
    sync_e2e_click_platform_button,
    sync_e2e_create_topic_channel,
    sync_e2e_dismiss_pwa_install_banner,
    sync_e2e_open,
    sync_e2e_open_message_context_menu,
    sync_sidebar_channel_nav,
)
from tests.ui.e2e_worker import ui_e2e_subdomain_company2
from tests.ui.harness import AppUI, ui_wait_ws_open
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


async def _submit_message(composer: Locator) -> None:
    # Пустое поле показывает микрофон на месте кнопки отправки.
    button = composer.get_by_role("button", name=re.compile(r"^(Отправить|Send)$"))
    await expect(button).to_be_enabled()
    await button.click()


async def _send_message(page: Page, text: str) -> None:
    # Главный композитор канала живёт в .body-main; у drawer треда свой composer,
    # он остаётся в DOM даже скрытым — strict mode обязан резолвиться в один элемент.
    composer = page.locator(".body-main sync-message-composer")
    await expect(composer).to_be_visible(timeout=30_000)
    await composer.locator('textarea[data-canon="composer"]').fill(text)
    await _submit_message(composer)
    await expect(
        page.locator("sync-message-bubble").get_by_text(text, exact=True)
    ).to_be_visible(timeout=30_000)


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
async def system_operator(
    frontend_di: FrontendDi,
    worktracker_di: WorktrackerDi,
    unique_id: str,
) -> AsyncIterator[UserActor]:
    """Участник команды платформы (system) с доступом к очереди поддержки.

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
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    operator = UserActor(user_id=user_id)
    _ = await service.add_queue_member(
        company_id="system", work_queue_id=queue.work_queue_id, member=operator, actor_user_id=queue.owner_user_id
    )
    try:
        yield operator
    finally:
        await service.remove_queue_member(
            company_id=queue.company_id, work_queue_id=queue.work_queue_id, member=operator, actor_user_id=queue.owner_user_id,
        )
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


@pytest.fixture
def system_operator_token(system_operator: UserActor) -> str:
    return get_token_service().create_token(system_operator.user_id, company_id="system", roles=["member"])


@pytest_asyncio.fixture
async def system_agent_page(
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], system_operator_token: str,
) -> Page:
    return await ui_authenticated_page_factory(system_operator_token)


# ---------------------------------------------------------------------------
# 1. Приглашение по ссылке: join и двунаправленный диалог
# ---------------------------------------------------------------------------


@pytest.mark.scenario(
    service="sync",
    tag="channels",
    doc_slug="cross-company-invite-join",
    title="Sync: приглашение другой компании в канал по ссылке",
    description=(
        "**Для чего:** Пригласите коллегу из другой компании и проверьте, как он входит в общий "
        "канал.\n\n"
        "**Какие проблемы решает:** не нужно пересылать сообщения внешним участникам вручную — они "
        "пишут прямо в канал, а доступ ограничен whitelist доменов.\n\n"
        "**Результат:** участник другой компании читает и пишет в канале наравне с командой."
    ),
    title_en="Sync: invite another company into a channel by link",
    description_en=(
        "**Purpose:** Invite a colleague from another company and check how they join the shared "
        "channel.\n\n"
        "**Problems solved:** no manual relaying to external participants — they write directly in "
        "the channel while access stays limited by the domain whitelist.\n\n"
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
    await sync_e2e_open(sync_ui, ui_page_system)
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
    await sync_e2e_click_platform_button(edit.locator(".form-footer"), "Сохранить", "Save")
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
        "**Для чего:** Проверьте, какой доступ получит участник другой компании после приглашения.\n\n"
        "**Какие проблемы решает:** все сотрудники партнёрской компании видят канал в своём списке "
        "чатов автоматически, вступать по ссылке не нужно.\n\n"
        "**Результат:** канал живёт в инбоксах обеих компаний, переписка идёт в обе стороны."
    ),
    title_en="Sync: shared channel of two companies via access grant",
    description_en=(
        "**Purpose:** Check what access an external team member receives after joining.\n\n"
        "**Problems solved:** every member of the partner company sees the channel in their chat list "
        "automatically — no link joining needed.\n\n"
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
    await sync_e2e_open(sync_ui, ui_page_system)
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
    await sync_e2e_open(SYNC_UI_COMPANY2, ui_page_company2)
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
        "**Для чего:** Напишите в канал поддержки и найдите ответ команды платформы.\n\n"
        "**Какие проблемы решает:** не нужно искать почту поддержки — диалог идёт в привычном "
        "интерфейсе сообщений, ответ приходит в тот же канал.\n\n"
        "**Результат:** поддержка отвечает в канале обращения, переписка сохраняется."
    ),
    title_en="Sync: reach platform support from chat",
    description_en=(
        "**Purpose:** Post to the support channel and locate the platform team’s reply.\n\n"
        "**Problems solved:** no searching for a support mailbox — the conversation happens in the "
        "familiar messaging interface, the reply arrives in the same channel.\n\n"
        "**Result:** support answers in the request channel, the history is preserved."
    ),
)
@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_support_channel_system_agent_replies(
    scenario: ScenarioRecorder,
    sync_ui: AppUI,
    ui_page_company2_member: Page,
    system_agent_page: Page,
    unique_id: str,
) -> None:
    await sync_e2e_open(SYNC_UI_COMPANY2, ui_page_company2_member)
    support_item = ui_page_company2_member.locator("sync-sidebar platform-user .support-entry")
    await expect(support_item).to_be_visible(timeout=15_000)
    async with ui_page_company2_member.context.expect_page() as support_tab_event:
        await support_item.click()
    support_page = await support_tab_event.value
    await support_page.wait_for_load_state("domcontentloaded")
    await expect(support_page.locator("sync-message-composer")).to_be_visible(timeout=45_000)
    await scenario.step(
        "Откройте поддержку над профилем",
        support_page,
        label_en="Open Support above your profile",
        details=(
            "Нажмите «Поддержка» над профилем. Общий чат видят все сотрудники компании и команда поддержки. "
            "Если при пополнении баланса появилась ошибка, нажмите «Поддержка» под сообщением об ошибке. "
            "Откроется личный чат. Его видите только вы и операторы поддержки."
        ),
        details_en=(
            "Select Support above your profile. Everyone in your company and the support team can read the shared chat. "
            "If a top-up fails, select Support below the error message. "
            "This opens a private chat that only you and the support agents can read."
        ),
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

    # Сотрудник выбирает клиента по поддомену из списка, без знания channel_id.
    origin = sync_ui.company_origin("system")
    await system_agent_page.goto(f"{origin}/sync/", wait_until="domcontentloaded")
    await sync_ui.expect_shell(system_agent_page)
    await sync_e2e_dismiss_pwa_install_banner(system_agent_page)
    await ui_wait_ws_open(system_agent_page)
    address = f"@{ui_e2e_subdomain_company2()}"
    row = system_agent_page.locator("sync-sidebar sync-channel-row").filter(
        has=system_agent_page.locator(".support-address").filter(
            has_text=re.compile(rf"^{re.escape(address)}\s*·\s*(Общий чат|Company chat)\s*$")
        ),
    )
    folder = system_agent_page.locator("sync-sidebar .support-toggle")
    await expect(folder).to_have_attribute("aria-expanded", "false", timeout=30_000)
    await expect(row).to_have_count(0)
    await folder.press("Enter")
    await expect(folder).to_have_attribute("aria-expanded", "true")
    await expect(row).to_have_count(1, timeout=30_000)
    await row.locator(".row-body").click()
    await expect(system_agent_page.locator(".choose-question")).to_be_visible(timeout=45_000)
    await expect(folder).to_have_attribute("aria-expanded", "true")
    await folder.press("Space")
    await expect(folder).to_have_attribute("aria-expanded", "false")
    await expect(row).to_have_count(0)
    await expect(system_agent_page.locator(".body-main sync-message-composer")).to_have_count(0)
    assert _channel_id_from_url(system_agent_page) == _channel_id_from_url(support_page)
    for page in [support_page, system_agent_page]:
        await expect(page.locator("sync-chat-header .subtitle")).to_contain_text(address)
        await expect(page.locator(".support-audience")).to_contain_text(address)
    await _expect_message(system_agent_page, question)
    await scenario.step(
        "Команда платформы видит обращение",
        system_agent_page,
        label_en="Platform team sees the request",
        details="В Sync откройте «Чаты поддержки» после обычных чатов и выберите компанию по @адресу.",
        details_en="In Sync, expand Support chats below your regular chats and choose the company by its @address.",
        screenshot_name="agent-sees-request",
        focus=None,
    )

    answer = f"Включите приглашение в настройках канала — инструкция внутри {unique_id}"
    agent_question = system_agent_page.locator("sync-message-bubble").filter(has_text=question)
    await agent_question.locator(".question-replies").click()
    thread = system_agent_page.locator("sync-thread-drawer")
    await expect(thread.locator(".audience")).to_contain_text(address)
    await expect(thread.locator("sync-message-composer")).to_have_count(0)
    await thread.locator(".claim").click(timeout=30_000)
    await thread.locator('textarea[data-canon="composer"]').fill(answer)
    await _submit_message(thread)
    await expect(thread.get_by_text(answer, exact=True)).to_be_visible(timeout=30_000)
    await scenario.step(
        "Агент отвечает в канале обращения",
        system_agent_page,
        label_en="Agent answers in the request channel",
        details="Под сообщением нажмите «Ответы по вопросу». Проверьте поддомен компании и нажмите «Взять в работу». Затем отправьте ответ.",
        details_en="Select View and reply below the question. Check the company subdomain and select Take before replying.",
        screenshot_name="agent-answer-sent",
        focus=None,
    )

    await expect(agent_question.locator(".reply-title")).to_contain_text("1 ответ", timeout=30_000)
    await expect(agent_question.locator(".new-reply")).to_have_count(0)
    customer_question = support_page.locator("sync-message-bubble").filter(has_text=question)
    await expect(customer_question.locator(".new-reply")).to_have_text("1", timeout=30_000)
    await expect(customer_question.locator(".reply-title time")).to_be_visible()
    await support_page.reload(wait_until="domcontentloaded")
    await expect(customer_question.locator(".new-reply")).to_have_text("1", timeout=30_000)
    await customer_question.locator(".question-replies").click(timeout=30_000)
    await expect(customer_question.locator(".new-reply")).to_have_count(0, timeout=30_000)
    await expect(support_page.locator("sync-thread-drawer").get_by_text(answer, exact=True)).to_be_visible(timeout=30_000)
    await expect(support_page.locator(".body-main").get_by_text(answer, exact=True)).to_have_count(0)
    answer_bubble = support_page.locator("sync-thread-drawer sync-message-bubble").filter(has_text=answer)
    await expect(answer_bubble.locator(".team-reply")).to_be_visible()
    answer_id = await answer_bubble.get_attribute("data-id")
    assert answer_id
    await support_page.goto(f"{support_page.url.split('?')[0]}?message={answer_id}", wait_until="domcontentloaded")
    await expect(answer_bubble).to_be_visible(timeout=30_000)
    await expect(answer_bubble.locator(".team-reply")).to_be_visible()
    await expect(customer_question.locator(".new-reply")).to_have_count(0)
    await expect(customer_question.locator(".reply-title")).to_contain_text("1 ответ")
    await expect(support_page.locator("sync-thread-drawer .audience")).to_contain_text(address)
    await scenario.step(
        "Ответ поддержки получен",
        support_page,
        label_en="Support reply received",
        details=(
            "**Демонстрация результата.** Откройте ответы под вопросом. Ветка доступна и после перезагрузки.\n\n"
            "**Итог.** Поддержка доступна прямо из чата — без почты и внешних систем."
        ),
        details_en=(
            "**Result demonstration.** Open the replies below the question. The thread remains available after reloading.\n\n"
            "**Summary.** Support is reachable right from chat — no email or external systems."
        ),
        screenshot_name="support-reply-received",
        focus=None,
    )
    await support_page.locator("sync-thread-drawer .close").click()
    customer_id = await customer_question.get_attribute("my-user-id")
    assert customer_id
    composer = thread.locator('textarea[data-canon="composer"]')
    await composer.fill(f"Проверьте доступ, @{customer_id}")
    await thread.locator(f'.mention-popup [data-user-id="{customer_id}"]').click()
    await _submit_message(thread)
    await expect(customer_question.locator(".reply-mention")).to_be_visible(timeout=30_000)
    await expect(agent_question.locator(".reply-mention")).to_have_count(0)
    await composer.fill("Инструкция обновлена")
    await _submit_message(thread)
    await expect(customer_question.locator(".new-reply")).to_have_text("2", timeout=30_000)
    await expect(customer_question.locator(".reply-mention")).to_be_visible()
    await customer_question.locator(".question-replies").click()
    await expect(support_page.locator("sync-thread-drawer .mention")).to_be_visible(timeout=30_000)
    await expect(customer_question.locator(".reply-mention")).to_have_count(0, timeout=30_000)
    await expect(customer_question.locator(".reply-title")).to_contain_text("3 ответа")
    await support_page.close()


@pytest.mark.asyncio
@pytest.mark.timeout(150)
async def test_removing_operator_closes_both_live_private_views(
    sync_ui: AppUI, system_operator: UserActor, system_operator_token: str, system_agent_page: Page,
    ui_authenticated_page_factory: Callable[..., Awaitable[Page]], worktracker_di: WorktrackerDi,
    ui_page_company2_member: Page, unique_id: str, tmp_path: Path,
) -> None:
    customer = ui_page_company2_member
    _ = await customer.goto(f"{SYNC_UI_COMPANY2.origin}/sync/support?private=1", wait_until="domcontentloaded")
    await expect(customer.locator(".support-audience")).to_contain_text("только автор", timeout=30_000)
    question = f"Вопрос до отзыва доступа {unique_id}"
    png_path = tmp_path / "question.png"
    _ = png_path.write_bytes(_visible_png())
    composer = customer.locator(".body-main sync-message-composer")
    await composer.locator("input#photopick").set_input_files(str(png_path))
    await expect(composer.locator(".att").filter(has_text=png_path.name)).to_be_visible(timeout=30_000)
    await _send_message(customer, question)
    original = customer.locator(".body-main sync-message-bubble").filter(has=customer.get_by_text(question, exact=True))
    await expect(original.locator(".question-replies")).to_be_visible(timeout=30_000)
    private = _channel_id_from_url(customer)
    address = f"{sync_ui.company_origin('system')}/sync/c/{private}"
    phone = await ui_authenticated_page_factory(system_operator_token, mobile=True)
    assert phone.context is not system_agent_page.context
    viewers = system_agent_page, phone
    for page in viewers:
        _ = await page.goto(address, wait_until="domcontentloaded")
        await sync_ui.expect_shell(page)
        await _expect_message(page, question)
        await ui_wait_ws_open(page)
        await sync_e2e_dismiss_pwa_install_banner(page)
        attachment = page.locator("sync-message-bubble").filter(has=page.get_by_text(question, exact=True)).locator(".image-wrap")
        await attachment.click()
        await expect(page.locator("platform-file-viewer-modal")).to_be_visible(timeout=15_000)
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    assert await service.remove_queue_member(
        company_id=queue.company_id, work_queue_id=queue.work_queue_id,
        member=system_operator, actor_user_id=queue.owner_user_id,
    )
    for page in viewers:
        await expect(page.locator("platform-file-viewer-modal")).to_have_count(0, timeout=30_000)
        await expect(page.get_by_text(question, exact=True)).to_have_count(0, timeout=30_000)
        await expect(page).not_to_have_url(re.compile(re.escape(private)), timeout=20_000)
        _ = await page.goto(address, wait_until="domcontentloaded")
        await expect(page.locator("sync-message-list").get_by_role("alert")).to_be_visible(timeout=30_000)
        await expect(page.get_by_text(question, exact=True)).to_have_count(0)
    await _expect_message(customer, question)


@pytest.mark.asyncio
@pytest.mark.timeout(200)
async def test_support_owner_adds_operator_from_tasks(
    sync_ui: AppUI,
    worktracker_ui: AppUI,
    worktracker_di: WorktrackerDi,
    ui_page_company2_member: Page,
    system_operator: UserActor,
    system_agent_page: Page,
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]],
    unique_id: str,
) -> None:
    """Сотрудник узнаёт владельца в Sync, тот добавляет его в Задачах без смены прав компании."""
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    assert await service.remove_queue_member(
        company_id=queue.company_id, work_queue_id=queue.work_queue_id,
        member=system_operator, actor_user_id=queue.owner_user_id,
    )
    tasks_url = f"{worktracker_ui.company_origin('system')}/worktracker/queues"
    staff = system_agent_page
    detail_url = f"{tasks_url}/{queue.work_queue_id}"
    _ = await staff.goto(detail_url, wait_until="domcontentloaded")
    await expect(staff.locator("worktracker-queue-detail-page [role=status]")).to_contain_text(
        "Очередь недоступна", timeout=30_000,
    )
    await expect(staff.locator(".candidate-row, .member-row")).to_have_count(0)
    await staff.locator("worktracker-queue-detail-page platform-button").filter(has_text="Очереди").click()
    await expect(staff.locator("worktracker-queues-page .access-hint")).to_contain_text("только участники")
    await expect(staff.locator(".queue-row").filter(has_text=queue.work_queue_slug)).to_have_count(0)
    customer = ui_page_company2_member
    await sync_e2e_open(SYNC_UI_COMPANY2, customer)
    _ = await customer.goto(f"{SYNC_UI_COMPANY2.origin}/sync/support", wait_until="domcontentloaded")
    question = f"Вопрос новому оператору {unique_id}"
    await _send_message(customer, question)
    channel_id = _channel_id_from_url(customer)
    question_url = f"{sync_ui.company_origin('system')}/sync/c/{channel_id}"
    _ = await staff.goto(question_url, wait_until="domcontentloaded")
    await sync_ui.expect_shell(staff)
    await sync_e2e_dismiss_pwa_install_banner(staff)
    await ui_wait_ws_open(staff)
    replies = staff.locator("sync-message-bubble").filter(has_text=question).locator(".question-replies")
    await replies.click(timeout=30_000)
    thread = staff.locator("sync-thread-drawer")
    contact = thread.locator(".assignment platform-user-chip")
    await expect(contact).to_have_attribute("user-id", queue.owner_user_id, timeout=30_000)
    await expect(thread.locator(".claim, .notes, .back-to-inbox, sync-message-composer")).to_have_count(0)
    await thread.locator(".check-access").click()
    await expect(contact).to_be_visible()
    await contact.click()
    profile = staff.locator("platform-user-info-modal")
    await profile.get_by_text("Написать в Sync", exact=True).click()
    await expect(profile).to_be_hidden()
    await staff.wait_for_url(lambda url: "/sync/c/" in url and channel_id not in url, timeout=20_000)
    direct_id = _channel_id_from_url(staff)
    await expect(staff.locator(".body-main sync-message-composer")).to_be_visible(timeout=20_000)
    await staff.locator("sync-chat-header .avatar").click()
    await expect(profile).to_have_js_property("userId", queue.owner_user_id)
    await profile.get_by_text("Написать в Sync", exact=True).click()
    await expect(profile).to_be_hidden()
    assert _channel_id_from_url(staff) == direct_id
    _ = await staff.goto(question_url, wait_until="domcontentloaded")
    await replies.click(timeout=30_000)
    await expect(contact).to_be_visible(timeout=20_000)

    token = get_token_service().create_token(queue.owner_user_id, company_id=queue.company_id)
    owner = await ui_authenticated_page_factory(token)
    _ = await owner.goto(tasks_url, wait_until="domcontentloaded")
    await owner.locator(".queue-row").filter(has_text=queue.work_queue_slug).click(timeout=30_000)
    detail = owner.locator("worktracker-queue-detail-page")
    await expect(detail.locator(".member-row").filter(has_text="Владелец").first).to_be_visible(timeout=30_000)
    await expect(detail.locator(".member-row").filter(has_text="Владелец").locator("platform-button")).to_have_count(0)
    await detail.locator(".add-block input").fill(f"{system_operator.user_id}@system.test")
    add = detail.locator(".candidate-row")
    await expect(add).to_have_count(1, timeout=20_000)
    await expect(add.locator("platform-user-chip")).to_have_attribute("user-id", system_operator.user_id)
    await add.click()
    await expect(detail.locator(f'.member-row platform-user-chip[user-id="{system_operator.user_id}"]')).to_be_visible()
    await expect(thread.locator(".claim")).to_be_visible(timeout=30_000)
    await expect(thread.locator(".check-access")).to_have_count(0)
    await thread.locator(".claim").click()
    reply = f"Ответ нового оператора {unique_id}"
    await thread.locator('textarea[data-canon="composer"]').fill(reply)
    await _submit_message(thread)
    await expect(thread.get_by_text(reply, exact=True)).to_be_visible(timeout=30_000)
    _ = await staff.goto(detail_url, wait_until="domcontentloaded")
    team = staff.locator("worktracker-queue-detail-page")
    await expect(team.locator(".member-row").filter(has_text="Владелец").first).to_be_visible(timeout=30_000)
    await expect(team.locator(".add-block, .member-row platform-button, worktracker-response-policy")).to_have_count(0)


@pytest.mark.asyncio
@pytest.mark.timeout(200)
async def test_private_question_in_operator_queue(
    sync_ui: AppUI,
    ui_page_company2: Page,
    ui_page_company2_member: Page,
    system_agent_page: Page,
    unique_id: str,
) -> None:
    customer = ui_page_company2_member
    await sync_e2e_open(SYNC_UI_COMPANY2, customer)
    async with customer.context.expect_page() as tab:
        await customer.locator("sync-sidebar platform-user .support-entry").click()
    chat = await tab.value
    switch = chat.locator(".support-audience platform-button")
    await expect(switch).to_be_visible(timeout=45_000)
    shared = _channel_id_from_url(chat)
    await switch.click()
    await expect(chat.locator(".support-audience")).to_contain_text("только автор", timeout=30_000)
    private_header = chat.locator("sync-chat-header")
    await expect(private_header.locator(".title")).to_have_text("Поддержка")
    await expect(private_header.locator(".subtitle")).to_contain_text(f"@{ui_e2e_subdomain_company2()}")
    await expect(private_header.locator(".subtitle")).to_contain_text("Личный вопрос")
    await expect(chat.locator('.support-audience platform-icon[name="lock"]')).to_be_visible()
    private = _channel_id_from_url(chat)
    assert private != shared
    try:
        question = f"Личный вопрос об учётной записи {unique_id}"
        await _send_message(chat, question)
        roots = chat.locator(".body-main sync-message-bubble")
        original = roots.filter(has=chat.get_by_text(question, exact=True))
        # A local pending bubble has a temporary UUID until Sync commits the question.
        await expect(original.locator(".question-replies")).to_be_visible(timeout=30_000)
        original_id = await original.get_attribute("data-id")
        assert original_id
        await switch.click()
        await expect(chat.locator(".support-audience")).to_contain_text("все участники", timeout=30_000)
        assert _channel_id_from_url(chat) == shared
        await expect(chat.get_by_text(question, exact=True)).to_have_count(0)
        agent = system_agent_page
        await agent.goto(f"{sync_ui.company_origin('system')}/sync/", wait_until="domcontentloaded")
        await sync_ui.expect_shell(agent)
        await sync_e2e_dismiss_pwa_install_banner(agent)
        await ui_wait_ws_open(agent)
        inbox = agent.locator("sync-sidebar .support-inbox")
        await expect(inbox).to_have_count(0)
        await agent.locator("sync-sidebar .support-toggle").click(timeout=30_000)
        await expect(inbox).to_be_visible(timeout=20_000)
        await inbox.click()
        card = agent.locator(f'sync-support-inbox article[data-channel="{private}"][data-message="{original_id}"]')
        await expect(card).to_contain_text(f"@{ui_e2e_subdomain_company2()}", timeout=45_000)
        await expect(card.locator(".audience")).to_have_text("Личный вопрос")
        await expect(card.locator("platform-work-item-row")).to_contain_text(question, timeout=20_000)
        await card.locator(".claim").click()
        await expect(card.locator(".resolve")).to_be_visible(timeout=20_000)
        await card.locator(".release").click()
        await expect(card.locator(".claim")).to_be_visible(timeout=20_000)
        await card.locator(".claim").click()
        await expect(card.locator(".resolve")).to_be_visible(timeout=20_000)
        await card.locator(".reply").click()
        await expect(agent.locator("sync-thread-drawer .audience")).to_contain_text("только автор", timeout=30_000)
        assert _channel_id_from_url(agent) == private
        drawer = agent.locator("sync-thread-drawer")
        await expect(drawer.locator("sync-message-bubble").get_by_text(question, exact=True)).to_be_visible(timeout=30_000)
        await expect(drawer.locator(".question-replies")).to_have_count(0)
        answer = "Уточните, какой раздел недоступен"
        await drawer.locator("textarea").fill(answer)
        await drawer.locator(".notes").click()
        notes = agent.locator("platform-work-item-modal worktracker-activity-thread")
        await expect(notes).to_contain_text("Только для команды поддержки", timeout=20_000)
        internal = f"Не отправлять клиенту {unique_id}"
        await notes.locator("textarea").fill(internal)
        await notes.locator("button.wt-composer-send").click()
        await expect(notes.locator(".wt-comment-text").filter(has_text=internal)).to_have_count(1, timeout=20_000)
        await agent.keyboard.press("Escape")
        await expect(notes).to_have_count(0)
        await expect(drawer.locator("textarea")).to_have_value(answer)
        await expect(drawer.locator(".question-replies")).to_have_count(0)

        # The customer company's owner has a separate session, but no access
        # to their colleague's private conversation, even with its exact URL.
        owner = ui_page_company2
        _ = await owner.goto(f"{SYNC_UI_COMPANY2.origin}/sync/c/{private}", wait_until="domcontentloaded")
        await expect(owner.locator("sync-message-list").get_by_role("alert")).to_be_visible(timeout=30_000)
        await expect(owner.locator(".body-main sync-message-composer")).to_have_count(0)
        await expect(owner.get_by_text(question, exact=True)).to_have_count(0)
        await expect(owner.get_by_text(internal, exact=True)).to_have_count(0)
        _ = await owner.goto(f"{SYNC_UI_COMPANY2.origin}/sync/support", wait_until="domcontentloaded")
        await expect(owner.locator(".support-audience")).to_contain_text("все участники", timeout=30_000)
        assert _channel_id_from_url(owner) == shared
        await expect(owner.locator(".body-main sync-message-composer")).to_be_visible()
        await expect(drawer.locator("textarea")).to_have_value(answer)
        await drawer.locator(".decisions .wait").click(timeout=20_000)
        await chat.locator(".question-tabs .company").click()
        history = chat.locator(".history")
        await expect(history.locator(".scope")).to_have_text("Общие вопросы компании")
        await expect(history.locator("article, p[role=status]").first).to_be_visible(timeout=20_000)
        await expect(history.get_by_text(question, exact=True)).to_have_count(0)
        await chat.locator(".question-tabs .mine").click()
        personal = history.locator("article").filter(has_text=question)
        await expect(personal.locator(".audience")).to_have_text("Личный вопрос", timeout=20_000)
        await personal.locator(".reply").click()
        await expect(original.locator(".question-state")).to_have_text("Ожидает уточнения", timeout=30_000)
        assert _channel_id_from_url(chat) == private
        client_drawer = chat.locator("sync-thread-drawer")
        await expect(client_drawer.get_by_text("Уточните, какой раздел недоступен", exact=True)).to_be_visible(timeout=20_000)
        await expect(client_drawer.get_by_text(internal, exact=True)).to_have_count(0)
        await expect(client_drawer.locator(".assignment [role=status]")).to_have_text("Ожидает уточнения")
        for hidden in (question, answer, internal):
            await expect(owner.get_by_text(hidden, exact=True)).to_have_count(0)
        await client_drawer.locator("textarea").fill("Профиль")
        await _submit_message(client_drawer)
        await expect(drawer.get_by_text("Профиль", exact=True)).to_be_visible(timeout=20_000)
        await expect(original.locator(".question-state")).to_have_text("В работе", timeout=30_000)
        await client_drawer.locator(".close").click()
        await drawer.locator("textarea").fill("Доступ к профилю восстановлен")
        await drawer.locator(".decisions .resolve").click(timeout=20_000)
        await expect(drawer.locator("sync-message-composer")).to_have_count(0, timeout=30_000)
        await drawer.locator(".back-to-inbox").click()
        await expect(agent.locator("sync-support-inbox")).to_be_visible(timeout=20_000)
        await expect(card).to_have_count(0, timeout=20_000)
        await expect(chat.locator(".support-audience")).to_contain_text("только автор", timeout=30_000)
        await expect(original.locator(".question-state")).to_have_text("Решён", timeout=30_000)
        await chat.reload(wait_until="domcontentloaded")
        await expect(original.locator(".question-state")).to_have_text("Решён", timeout=30_000)
        await original.locator(".question-replies").click()
        await expect(chat.locator("sync-thread-drawer sync-message-composer")).to_have_count(0)
        await chat.locator("sync-thread-drawer .continue").click()
        followup = f"Уточнение по закрытому вопросу {unique_id}"
        await _send_message(chat, followup)
        continued = roots.filter(has=chat.get_by_text(followup, exact=True))
        await expect(continued.locator(".question-replies")).to_have_count(1)
        await expect(original.locator(".question-replies")).to_have_count(1)
        await expect(original.locator(".question-state")).to_have_text("Решён")
        await expect(continued.locator(".question-state")).to_have_text("Вопрос принят", timeout=30_000)
        await continued.locator(".question-replies").click()
        await expect(client_drawer.locator(".decisions")).to_have_count(0)
        await expect(client_drawer.locator(".assignment [role=status]")).to_have_text("Вопрос принят")
        confirm = client_drawer.get_by_role("button", name="Отметить решённым", exact=True)
        await expect(confirm).to_be_visible()
        await expect(confirm).to_be_enabled()
        await confirm.click(timeout=20_000)
        await client_drawer.locator(".confirm-done").click(timeout=20_000)
        await expect(client_drawer.locator(".continue")).to_be_visible(timeout=20_000)
        await expect(continued.locator(".question-state")).to_have_text("Решён")
        await chat.reload(wait_until="domcontentloaded")
        await expect(continued.locator(".question-state")).to_have_text("Решён", timeout=20_000)
    finally:
        await chat.close()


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
    await sync_e2e_open(sync_ui, ui_page_system)
    await _create_channel_and_open(ui_page_system, channel_name)
    channel_id = _channel_id_from_url(ui_page_system)
    async with asyncio.TaskGroup() as pages:
        _ = pages.create_task(_send_message(ui_page_system, f"Для компании A {unique_id}"))
        _ = pages.create_task(sync_e2e_open(SYNC_UI_COMPANY2, ui_page_company2))

    # Дождаться своего канала в загруженном списке второй компании.
    _ = await sync_e2e_create_topic_channel(ui_page_company2, unique_id, channel_prefix="Свой канал")
    await expect(sync_sidebar_channel_nav(ui_page_company2, channel_name)).to_have_count(0)

    # На своём хосте B проходит авторизацию. Отказ должен прийти именно от чата.
    _ = await ui_page_company2.goto(
        f"{SYNC_UI_COMPANY2.origin}/sync/c/{channel_id}", wait_until="domcontentloaded"
    )
    await expect(ui_page_company2.locator("sync-message-list").get_by_role("alert")).to_be_visible()
    await expect(ui_page_company2.locator("sync-message-bubble")).to_have_count(0)
    await expect(ui_page_company2.locator(".body-main sync-message-composer")).to_have_count(0)


# ---------------------------------------------------------------------------
# 5-6. Полная совместная работа: вложения+реакции и треды+редактирование
# ---------------------------------------------------------------------------


async def _seed_shared_channel(
    sync_ui: AppUI,
    ui_page_system: Page,
    channel_name: str,
) -> str:
    """Канал компании A с грантом компании B, открытый в браузере A.

    Сетап компактный: A создаёт канал через модалку, грант — реальный REST.
    Сторону B открывает `_open_shared_channel_company2`. Возвращает channel_id.
    """
    await sync_e2e_open(sync_ui, ui_page_system)
    await _create_channel_and_open(ui_page_system, channel_name)
    channel_id = _channel_id_from_url(ui_page_system)
    grant = await ui_page_system.context.request.put(
        f"{sync_ui.origin}/sync/api/v1/channels/{channel_id}/company-grants",
        data={"subdomains": [ui_e2e_subdomain_company2()]},
    )
    assert grant.status == 200, await grant.text()
    return channel_id


async def _open_shared_channel_company2(
    ui_page_company2: Page, channel_name: str
) -> None:
    await sync_e2e_open(SYNC_UI_COMPANY2, ui_page_company2)
    await sync_sidebar_channel_nav(ui_page_company2, channel_name).click()
    await expect(ui_page_company2.locator("sync-message-composer")).to_be_visible(timeout=30_000)


@pytest.mark.scenario(
    service="sync",
    tag="channels",
    doc_slug="cross-company-collaboration-files",
    title="Sync: файлы и реакции в общем канале двух компаний",
    description=(
        "**Для чего:** Поделитесь файлом в общем канале и проверьте, что коллега из другой компании "
        "его видит.\n\n"
        "**Какие проблемы решает:** внешняя команда видит вложения с превью прямо в ленте — не нужны "
        "файлообменники и почта.\n\n"
        "**Результат:** файлы и реакции проходят через границу компаний как внутри одной команды."
    ),
    title_en="Sync: files and reactions in a two-company shared channel",
    description_en=(
        "**Purpose:** Share a file in a channel and verify that an external colleague can see it.\n\n"
        "**Problems solved:** the external team sees attachments with inline previews — no "
        "file-sharing services or email needed.\n\n"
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
        sync_ui, ui_page_system, channel_name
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
    async def _wait_for_mockup(page: Page) -> None:
        image = page.locator("sync-message-bubble").filter(has_text=caption).locator(".image-wrap img").first
        await expect(image).to_be_visible(timeout=30_000)
        await image.evaluate("img => img.decode()")

    await _submit_message(composer)
    await expect(
        ui_page_system.locator("sync-message-bubble").get_by_text(caption, exact=True)
    ).to_be_visible(timeout=60_000)
    await _wait_for_mockup(ui_page_system)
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
    await _open_shared_channel_company2(ui_page_company2, channel_name)
    await _wait_for_mockup(ui_page_company2)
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
        "**Для чего:** Обсудите сообщение с партнёром из другой компании в отдельной ветке.\n\n"
        "**Какие проблемы решает:** детальные обсуждения не засоряют основную ленту, а правки видны "
        "обеим сторонам мгновенно.\n\n"
        "**Результат:** треды и редактирование работают через границу компаний в реальном времени."
    ),
    title_en="Sync: threads and message edits in a two-company shared channel",
    description_en=(
        "**Purpose:** Discuss a message with an external partner in a separate thread.\n\n"
        "**Problems solved:** detailed discussions do not clutter the main feed, and edits are "
        "visible to both sides instantly.\n\n"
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
        sync_ui, ui_page_system, channel_name
    )

    # ── A: корневое сообщение для треда ──
    root_text = f"Обсудим детали в треде {unique_id}"
    await _send_message(ui_page_system, root_text)

    # ── B: открывает канал, открывает тред на сообщении A, отвечает ──
    await _open_shared_channel_company2(ui_page_company2, channel_name)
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
    await sync_e2e_open_message_context_menu(ui_page_company2, root_bubble_b, require_own=False)
    await sync_e2e_click_message_context_item(ui_page_company2, "Открыть тред", "Open thread")
    drawer_b = ui_page_company2.locator("sync-thread-drawer")
    await expect(drawer_b).to_have_attribute("open", "", timeout=15_000)
    # Действие партнёра не переключает чужой экран. Второй участник
    # открывает ту же ветку по корню и получает ответы без перезагрузки.
    drawer_a = ui_page_system.locator("sync-thread-drawer")
    await expect(drawer_a).not_to_have_attribute("open", "")
    root_bubble_a = ui_page_system.locator(".body-main sync-message-bubble").filter(has_text=root_text)
    await sync_e2e_open_message_context_menu(ui_page_system, root_bubble_a)
    await sync_e2e_click_message_context_item(ui_page_system, "Открыть тред", "Open thread")
    await expect(drawer_a).to_have_attribute("open", "", timeout=15_000)
    thread_id = await drawer_b.locator("sync-message-list").evaluate("el => el.threadId")
    assert thread_id
    await expect(drawer_a.locator("sync-message-list")).to_have_js_property("threadId", thread_id)
    reply_text = f"Детали от партнёра {unique_id}"
    thread_composer = drawer_b.locator("sync-message-composer")
    await thread_composer.locator('textarea[data-canon="composer"]').fill(reply_text)
    await _submit_message(thread_composer)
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
    await sync_e2e_open_message_context_menu(ui_page_company2, own_bubble)
    await sync_e2e_click_message_context_item(ui_page_company2, "Редактировать", "Edit")
    b_composer = ui_page_company2.locator(".body-main sync-message-composer")
    await b_composer.locator('textarea[data-canon="composer"]').fill(edited_text)
    await _submit_message(b_composer)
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
