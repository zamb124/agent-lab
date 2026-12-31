"""Сгенерированные сценарии документации для базового onboarding платформы."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from playwright.async_api import Page, expect

from tests.ui.browser_auth import add_auth_token_cookie
from tests.ui.e2e.platform_menu import (
    language_button,
    open_mobile_user_menu,
    open_user_menu,
    select_language,
)
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_open
from tests.ui.e2e_worker import ui_e2e_subdomain, ui_e2e_subdomain_company2
from tests.ui.harness import AppUI
from tests.ui.ingress import ui_ingress
from tests.ui.scenario_doc import ScenarioRecorder


async def _close_modal(page: Page, selector: str) -> None:
    host = page.locator(selector).first
    if await host.count() == 0:
        return
    await host.evaluate(
        "\n        (el) => {\n            if (typeof el.close === 'function') el.close();\n            else el.removeAttribute('open');\n        }\n        "
    )
    await expect(host).not_to_be_visible(timeout=10000)


@pytest.mark.scenario(
    service="platform",
    tag="onboarding",
    doc_slug="main-dashboard-user-menu",
    title="Где в Linnex сменить компанию и посмотреть встречи",
    description=(
        "**Для чего:** Проверьте, с какой командой вы сейчас работаете.\n\n"
        "**Какие проблемы решает:** Утром у вас созвон в студии, а после обеда — встреча с заказчиком. "
        "У каждой команды своя компания в Linnex. Как перейти из одной в другую, "
        "если под рукой нет ссылки?\n\n"
        "**Результат:** Вы найдёте обе компании под своим именем "
        "и сможете открыть календарь из того же меню."
    ),
    title_en="Platform basics: entry, Dashboard, and user menu",
    description_en=(
        "**Purpose:** Open the dashboard user menu and locate a section.\n\n"
        "**Problems solved:** the Dashboard collects company services in one window — no need to "
        "remember addresses; the user menu keeps profile, companies, language, theme and sign-out in "
        "one place.\n\n"
        "**Result:** you confidently enter the platform, navigate the main screen and manage personal "
        "settings."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_platform_main_dashboard_user_menu_scenario(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_company2: Page
) -> None:
    page = ui_page_company2
    company_origin = frontend_ui.company_origin(ui_e2e_subdomain_company2())
    await page.goto(f"{company_origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("frontend-app")).to_be_visible(timeout=30000)
    await expect(page.locator("dashboard-page")).to_be_visible(timeout=30000)
    catalog = page.locator("dashboard-page platform-services-launcher")
    for service in ("flows", "networkle", "documents", "sync"):
        await expect(catalog.locator(f"a.tile[data-service-id='{service}']")).to_be_visible(
            timeout=30_000
        )
    for service in ("inference", "grafana"):
        await expect(catalog.locator(f"[data-service-id='{service}']")).to_have_count(0)
    await scenario.step(
        "Откройте главную страницу",
        page,
        label_en="Dashboard shows the company's main services. System-only services are hidden from a regular company.",
        screenshot_name="dashboard-shows-the-company-s-main-services-system-only-services-are-hidden-from-a-regular-company",
        details="Посмотрите в левый нижний угол. Там, под списком сервисов, ваше имя и фотография. На телефоне откройте профиль на нижней панели.",
        details_en="The main screen shows your company's services: documents, chats, tasks — the whole workspace in one window. Internal system services are hidden so they don't distract.",
        focus=None,
    )
    menu = await open_user_menu(page)
    await expect(menu.locator("[data-menu-action='apps']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='profile']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='company-selector']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='calendar']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='documentation']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='language']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='theme']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='logout']")).to_be_visible(timeout=30000)
    await scenario.step(
        "Нажмите на имя",
        page,
        label_en="Open the user menu. It contains apps, profile, company, calendar, documentation, language, theme, and sign out.",
        screenshot_name="open-the-user-menu-it-contains-apps-profile-company-calendar-documentation-language-theme-and-sign-out",
        details="Сразу под «Профилем» указана компания, куда вы вошли. Рядом с её названием есть стрелка. Нажмите на неё.",
        details_en="The user menu is open: profile, company switching, language, color theme and sign-out. Everything personal is collected in one place — no need to hunt through settings.",
        focus=menu.locator("[data-menu-action='logout']"),
    )
    await menu.locator("[data-menu-action='company-selector']").click()
    await expect(menu.locator(".company-list")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='create-company']")).to_be_visible(timeout=30000)
    await scenario.step(
        "Выберите компанию",
        page,
        label_en="Open the list and choose Create company",
        screenshot_name="the-company-row-opens-the-company-list-the-checkmark-shows-the-active-company-and-create-company-starts-a-new-company",
        details="Допустим, сейчас вы в студии. У её названия будет галочка. Чтобы зайти к заказчику, нажмите на название его компании. Не видите её в списке? Сначала примите приглашение. Кнопка «Создать компанию» откроет форму для новой, пустой компании.",
        details_en="The checkmark shows the current company. Use the button at the bottom to create another for yourself or your team.",
        focus=menu.locator("[data-menu-action='create-company']"),
    )
    await menu.locator("[data-menu-action='apps']").click()
    services_modal = page.locator("platform-services-modal").first
    await expect(services_modal).to_be_visible(timeout=30000)
    await expect(services_modal.locator("[data-service-id='flows']")).to_be_visible(timeout=30000)
    await expect(services_modal.locator("[data-service-id='inference']")).to_have_count(0)
    await scenario.step(
        "Где лежат документы",
        page,
        label_en="Apps opens the service launcher. It is a quick way to go to Flows, NetWorkle, Documents, Sync, or Wiki.",
        screenshot_name="apps-opens-the-service-launcher-it-is-a-quick-way-to-go-to-flows-networkle-documents-sync-or-wiki",
        details="Вернитесь в меню и откройте «Сервисы». Документ, который вы вчера правили вместе с коллегой, ищите в Documents. Если коллега просто прислал файл в чат, откройте переписку в Sync.",
        details_en="The Apps item opens the showcase of all platform services. One click — and you are in the tool you need: documents, chat, knowledge base or automations.",
        focus=services_modal.locator("[data-service-id='flows']"),
    )
    await _close_modal(page, "platform-services-modal")
    menu = await open_user_menu(page)
    await menu.locator("[data-menu-action='profile']").click()
    profile_modal = page.locator("platform-user-info-modal").first
    await expect(profile_modal).to_be_visible(timeout=30000)
    await scenario.step(
        "На какую почту пришло приглашение",
        page,
        label_en="Profile opens the user card with name, email, roles, and account actions.",
        screenshot_name="profile-opens-the-user-card-with-name-email-roles-and-account-actions",
        details="Сверьте адрес в «Профиле» с адресом получателя в письме. Бывает, что в Linnex вошли с личной почтой, а пригласили на рабочую.",
        details_en="The profile card shows your name, email and roles in the company. Personal account settings are changed here too.",
        focus=profile_modal,
    )
    await _close_modal(page, "platform-user-info-modal")
    menu = await open_user_menu(page)
    await expect(menu.locator("[data-menu-action='documentation']")).to_be_visible(timeout=30000)
    await expect(language_button(menu, "ru")).to_be_visible()
    await expect(language_button(menu, "en")).to_be_visible()
    await expect(menu.locator("[data-menu-action='theme']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='logout']")).to_be_visible(timeout=30000)
    await scenario.step(
        "Где переключить язык",
        page,
        label_en="The lower menu items: Documentation opens help, Language changes the locale, Theme switches appearance, and Logout signs out.",
        screenshot_name="the-lower-menu-items-documentation-opens-help-language-changes-the-locale-theme-switches-appearance-and-logout-signs-out",
        details="Если меню на английском, в самом низу, чуть выше кнопки выхода, найдите Language. Нажмите RU. Строкой ниже можно сменить тему.",
        details_en="The menu bottom: help, language switch, light/dark theme and sign-out. The interface speaks Russian and English — language changes instantly.",
        focus=menu.locator("[data-menu-action='logout']"),
    )
    await menu.locator("[data-menu-action='calendar']").click()
    calendar_modal = page.locator("platform-calendar-modal").first
    await expect(calendar_modal).to_be_visible(timeout=30000)
    await expect(calendar_modal.locator(".calendar-shell")).to_be_visible(timeout=30000)
    await expect(
        calendar_modal.locator(".month-grid, .week-grid, .day-timeline").first
    ).to_be_visible(timeout=30000)
    await expect(
        page.locator("glass-toast").filter(
            has_text=re.compile("Could not load events|Не удалось загрузить события|HTTP 500")
        )
    ).to_have_count(0)
    bounds = await calendar_modal.locator(".modal").evaluate(
        "\n        (el) => {\n            const r = el.getBoundingClientRect();\n            return {\n                left: r.left,\n                top: r.top,\n                right: r.right,\n                bottom: r.bottom,\n                width: r.width,\n                height: r.height,\n                vw: window.innerWidth,\n                vh: window.innerHeight,\n            };\n        }\n        "
    )
    assert bounds["left"] >= -1
    assert bounds["top"] >= -1
    assert bounds["right"] <= bounds["vw"] + 1
    assert bounds["bottom"] <= bounds["vh"] + 1
    await scenario.step(
        "Откройте «Календарь» в меню",
        page,
        label_en="Open Calendar to see today’s meetings.",
        screenshot_name="calendar-opens-the-fullscreen-calendar-the-modal-stays-inside-the-viewport-and-is-ready-to-use",
        details=(
            "**Демонстрация результата.** В календаре видны встречи. "
            "Для примера посмотрите, что у вас назначено на вторую половину дня.\n\n"
            "**Итог.** Пока календарь открыт, главная страница остаётся под ним. Закройте окно, чтобы вернуться к ней."
        ),
        details_en=(
            "**Result demonstration.** The calendar expands full-screen — meetings and events visible without "
            "scrolling. The window fits the screen neatly, nothing is cut off.\n\n"
            "**Summary.** Use the profile menu to open meetings and return to the dashboard."
        ),
        focus=None,
    )


@pytest.mark.asyncio
@pytest.mark.e2e
async def test_mobile_company_navigation(frontend_ui: AppUI, ui_page_company2: Page) -> None:
    page = ui_page_company2
    await page.set_viewport_size({"width": 320, "height": 750})
    origin = frontend_ui.company_origin(ui_e2e_subdomain_company2())
    await page.goto(f"{origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("dashboard-page")).to_be_visible(timeout=30000)
    menu = await open_mobile_user_menu(page)
    await expect(menu.locator(".user-avatar img")).to_be_visible()
    picker = menu.locator(".company-picker-toggle")
    await picker.click()
    await expect(menu.locator(".company-picker-list")).to_be_visible()
    await picker.click()
    await expect(menu.locator(".company-picker-list")).not_to_be_visible()
    await select_language(menu, "en")
    await expect(menu.locator('[data-menu-action="support"]')).to_have_text("Support")
    await select_language(menu, "ru")
    await menu.locator('a[href="/team"]').click()
    await expect(page.locator("frontend-team-page")).to_be_visible()
    await expect(menu).to_have_count(0)
    await expect(page).to_have_url(f"{origin}/team")
    await page.go_back()
    await expect(page.locator("dashboard-page")).to_be_visible()


@pytest.mark.asyncio
@pytest.mark.e2e
async def test_profile_support_same_channel(sync_ui: AppUI, ui_page_system: Page) -> None:
    page = ui_page_system
    await sync_e2e_open(sync_ui, page)
    urls = []
    await page.evaluate("window.open = () => null")
    for width, open_menu in [(1280, open_user_menu), (390, open_mobile_user_menu)]:
        await page.set_viewport_size({"width": width, "height": 844})
        menu = await open_menu(page)
        if width == 1280:
            await expect(page.locator("platform-user a[href*='/sync/support']")).to_have_count(1)
            await expect(menu.locator('[data-menu-action="support"]')).to_have_count(0)
            await expect(menu.locator('[data-menu-action="documentation"]')).to_be_visible()
            await page.keyboard.press("Escape")
            await expect(menu).to_have_count(0)
            entry = page.locator("platform-user .support-entry")
        else:
            entry = menu.locator('[data-menu-action="support"]')
        await expect(entry).to_have_count(1)
        await expect(entry).to_be_visible()
        async with page.context.expect_page(timeout=15000) as opened:
            await entry.click()
        support = await opened.value
        try:
            await expect(support.locator("sync-message-composer")).to_be_visible(timeout=30000)
            urls.append(support.url)
        finally:
            await support.close()
    assert urls[0] == urls[1]


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(140)
async def test_private_support_returns_after_login_and_browser_back(
    frontend_ui: AppUI, flows_ui: AppUI, sync_ui: AppUI, unused_tcp_port: int, ui_page_anonymous: Page,
    auth_token_system: str,
) -> None:
    """Возвращаемся в личный вопрос через реальный вход оболочки с восстановленной сессией."""
    page = ui_page_anonymous
    tenant = ui_e2e_subdomain()
    origin = f"http://{tenant}.lvh.me:{unused_tcp_port}"
    apex = f"http://lvh.me:{unused_tcp_port}"
    target = "/sync/support?from=wiki&private=1"
    async with ui_ingress(
        port=unused_tcp_port, origins={origin, apex}, frontend_port=frontend_ui.spec.port,
        flows_port=flows_ui.spec.port, sync_port=sync_ui.spec.port,
    ):
        try:
            # In production the authenticated shell and Sync use a single origin.
            login = origin + "/login?" + urlencode({"redirect_uri": origin + target})
            _ = await page.goto(login, wait_until="domcontentloaded")
            await expect(page.locator("auth-modal")).to_be_visible(timeout=30_000)
            await add_auth_token_cookie(page.context, auth_token_system)
            _ = await page.reload(wait_until="domcontentloaded")
            note = page.locator(".support-audience")
            await expect(note).to_contain_text("только автор", timeout=40_000)
            private = page.url
            assert private.startswith(origin + "/sync/c/")
            assert parse_qs(urlsplit(private).query) == {"from": ["wiki"]}
            field = page.locator(".body-main sync-message-composer textarea")
            draft = "Личный вопрос про Wiki"
            await field.fill(draft)
            await note.locator("platform-button").click()
            await expect(note).to_contain_text("все участники", timeout=30_000)
            await expect(field).to_have_value("")
            _ = await page.go_back(wait_until="domcontentloaded")
            await expect(page).to_have_url(private)
            await expect(note).to_contain_text("только автор")
            await expect(field).to_have_value(draft)
        finally:
            await page.close()
