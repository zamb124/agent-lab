"""Сгенерированные сценарии документации для базового onboarding платформы."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.flows_e2e_helpers import flows_company_origin
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


async def _close_modal(page: Page, selector: str) -> None:
    host = page.locator(selector).first
    if await host.count() == 0:
        return
    await host.evaluate(
        "\n        (el) => {\n            if (typeof el.close === 'function') el.close();\n            else el.removeAttribute('open');\n        }\n        "
    )
    await expect(host).not_to_be_visible(timeout=10000)


async def _open_user_menu(page: Page):
    button = page.locator("platform-user button.user-button").first
    await expect(button).to_be_visible(timeout=30000)
    await button.click()
    menu = page.locator("platform-user .user-menu").first
    await expect(menu).to_be_visible(timeout=30000)
    return menu


@pytest.mark.scenario(
    service="platform",
    tag="onboarding",
    doc_slug="main-dashboard-user-menu",
    title="Основные инструкции: вход, Dashboard и меню пользователя",
    description=(
        "**Для чего:** Откройте меню пользователя на главной странице и найдите нужный раздел.\n\n"
        "**Какие проблемы решает:** Dashboard собирает сервисы компании в одном окне — не нужно "
        "запоминать адреса; меню пользователя держит профиль, компании, язык, тему и выход в одном "
        "месте.\n\n"
        "**Результат:** вы уверенно входите в платформу, ориентируетесь на главном экране и "
        "управляете личными настройками."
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
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_company2: Page, _ui_subdomain_mappings
) -> None:
    page = ui_page_company2
    company_origin = flows_company_origin(frontend_ui.origin)
    await page.goto(f"{company_origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("frontend-app")).to_be_visible(timeout=30000)
    await expect(page.locator("dashboard-page")).to_be_visible(timeout=30000)
    await expect(page.locator("dashboard-service-card[svc-id='flows']")).to_be_visible(
        timeout=30000
    )
    await expect(page.locator("dashboard-service-card[svc-id='crm']")).to_be_visible(timeout=30000)
    await expect(page.locator("dashboard-service-card[svc-id='documents']")).to_be_visible(timeout=30000)
    await expect(page.locator("dashboard-service-card[svc-id='sync']")).to_be_visible(timeout=30000)
    await expect(page.locator("dashboard-service-card[svc-id='litserve']")).to_have_count(0)
    await expect(page.locator("dashboard-service-card[svc-id='grafana']")).to_have_count(0)
    await scenario.step(
        "Dashboard показывает основные сервисы компании. Системные сервисы здесь не показываются обычной компании.",
        page,
        label_en="Dashboard shows the company's main services. System-only services are hidden from a regular company.",
        screenshot_name="dashboard-shows-the-company-s-main-services-system-only-services-are-hidden-from-a-regular-company",
        details="Главный экран показывает сервисы вашей компании: документы, чаты, задачи — всё рабочее пространство в одном окне. Служебные системные сервисы скрыты, чтобы не отвлекать.",
        details_en="The main screen shows your company's services: documents, chats, tasks — the whole workspace in one window. Internal system services are hidden so they don't distract.",
        focus=None,
    )
    menu = await _open_user_menu(page)
    await expect(menu.locator("[data-menu-action='apps']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='profile']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='company-selector']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='calendar']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='documentation']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='language']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='theme']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='logout']")).to_be_visible(timeout=30000)
    await scenario.step(
        "Открываем меню пользователя. Здесь находятся сервисы, профиль, компания, календарь, документация, язык, тема и выход.",
        page,
        label_en="Open the user menu. It contains apps, profile, company, calendar, documentation, language, theme, and sign out.",
        screenshot_name="open-the-user-menu-it-contains-apps-profile-company-calendar-documentation-language-theme-and-sign-out",
        details="Меню пользователя раскрыто: здесь профиль, переключение компании, язык, тема оформления и выход из аккаунта. Всё личное собрано в одном месте — искать по настройкам не нужно.",
        details_en="The user menu is open: profile, company switching, language, color theme and sign-out. Everything personal is collected in one place — no need to hunt through settings.",
        focus=menu.locator("[data-menu-action='logout']"),
    )
    await menu.locator("[data-menu-action='company-selector']").click()
    await expect(menu.locator(".company-list")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='create-company']")).to_be_visible(timeout=30000)
    await scenario.step(
        "Пункт с названием компании раскрывает список компаний. Галочка показывает текущую компанию, а Create company создает новую компанию.",
        page,
        label_en="The company row opens the company list. The checkmark shows the active company, and Create company starts a new company.",
        screenshot_name="the-company-row-opens-the-company-list-the-checkmark-shows-the-active-company-and-create-company-starts-a-new-company",
        details="Пункт с названием компании раскрывает список ваших компаний. Галочка показывает, где вы сейчас; переключение — одним нажатием, а новая компания создаётся кнопкой внизу списка.",
        details_en="The company-name item expands the list of your companies. The checkmark shows where you are now; switching takes one click, and a new company is created with the button at the list bottom.",
        focus=menu.locator("[data-menu-action='create-company']"),
    )
    await menu.locator("[data-menu-action='apps']").click()
    services_modal = page.locator("platform-services-modal").first
    await expect(services_modal).to_be_visible(timeout=30000)
    await expect(services_modal.locator("[data-service-id='flows']")).to_be_visible(timeout=30000)
    await expect(services_modal.locator("[data-service-id='litserve']")).to_have_count(0)
    await scenario.step(
        "Пункт Apps открывает витрину сервисов. Это быстрый способ перейти в Flows, NetWorkle, Documents, Sync или Wiki.",
        page,
        label_en="Apps opens the service launcher. It is a quick way to go to Flows, NetWorkle, Documents, Sync, or Wiki.",
        screenshot_name="apps-opens-the-service-launcher-it-is-a-quick-way-to-go-to-flows-networkle-documents-sync-or-wiki",
        details="Пункт Apps открывает витрину всех сервисов платформы. Одно нажатие — и вы в нужном инструменте: документы, чат, база знаний или автоматизации.",
        details_en="The Apps item opens the showcase of all platform services. One click — and you are in the tool you need: documents, chat, knowledge base or automations.",
        focus=services_modal.locator("[data-service-id='flows']"),
    )
    await _close_modal(page, "platform-services-modal")
    menu = await _open_user_menu(page)
    await menu.locator("[data-menu-action='profile']").click()
    profile_modal = page.locator("platform-user-info-modal").first
    await expect(profile_modal).to_be_visible(timeout=30000)
    await scenario.step(
        "Пункт Profile открывает карточку пользователя: имя, email, роли и действия с аккаунтом.",
        page,
        label_en="Profile opens the user card with name, email, roles, and account actions.",
        screenshot_name="profile-opens-the-user-card-with-name-email-roles-and-account-actions",
        details="Карточка профиля показывает ваше имя, email и роли в компании. Здесь же меняются личные настройки аккаунта.",
        details_en="The profile card shows your name, email and roles in the company. Personal account settings are changed here too.",
        focus=profile_modal,
    )
    await _close_modal(page, "platform-user-info-modal")
    menu = await _open_user_menu(page)
    await expect(menu.locator("[data-menu-action='documentation']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='language'] [data-locale='ru']")).to_be_visible(
        timeout=30000
    )
    await expect(menu.locator("[data-menu-action='theme']")).to_be_visible(timeout=30000)
    await expect(menu.locator("[data-menu-action='logout']")).to_be_visible(timeout=30000)
    await scenario.step(
        "Нижние пункты меню: Documentation открывает справку, Language меняет язык, Theme переключает тему, Logout выходит из аккаунта.",
        page,
        label_en="The lower menu items: Documentation opens help, Language changes the locale, Theme switches appearance, and Logout signs out.",
        screenshot_name="the-lower-menu-items-documentation-opens-help-language-changes-the-locale-theme-switches-appearance-and-logout-signs-out",
        details="Нижняя часть меню: справка, переключение языка, светлая/тёмная тема и выход из аккаунта. Интерфейс говорит по-русски и по-английски — язык меняется мгновенно.",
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
        "Пункт Calendar открывает календарь на весь экран. Окно не уезжает за край окна и готова к работе.",
        page,
        label_en="Calendar opens the fullscreen calendar. The modal stays inside the viewport and is ready to use.",
        screenshot_name="calendar-opens-the-fullscreen-calendar-the-modal-stays-inside-the-viewport-and-is-ready-to-use",
        details=(
            "**Демонстрация результата.** Календарь раскрывается на весь экран — встречи и события видны без "
            "прокрутки. Окно вписано в экран аккуратно, ничего не обрезано.\n\n"
            "**Итог.** Из меню профиля можно перейти к встречам и вернуться к рабочему столу."
        ),
        details_en=(
            "**Result demonstration.** The calendar expands full-screen — meetings and events visible without "
            "scrolling. The window fits the screen neatly, nothing is cut off.\n\n"
            "**Summary.** Use the profile menu to open meetings and return to the dashboard."
        ),
        focus=None,
    )
