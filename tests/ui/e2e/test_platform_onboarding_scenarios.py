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
    description="**Для чего:** пройти маршрут «Основные инструкции: вход, Dashboard и меню пользователя» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Основные инструкции: вход, Dashboard и меню пользователя» выполнена и подтверждена на итоговом экране.",
    title_en="Platform basics: entry, Dashboard, and user menu",
    description_en="**Purpose:** complete “Platform basics: entry, Dashboard, and user menu” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Platform basics: entry, Dashboard, and user menu” is complete and confirmed on the final screen.",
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
    await expect(page.locator("dashboard-service-card[svc-id='rag']")).to_be_visible(timeout=30000)
    await expect(page.locator("dashboard-service-card[svc-id='sync']")).to_be_visible(timeout=30000)
    await expect(page.locator("dashboard-service-card[svc-id='litserve']")).to_have_count(0)
    await expect(page.locator("dashboard-service-card[svc-id='grafana']")).to_have_count(0)
    await scenario.step(
        "Dashboard показывает основные сервисы компании. Системные сервисы здесь не показываются обычной компании.",
        page,
        label_en="Dashboard shows the company's main services. System-only services are hidden from a regular company.",
        screenshot_name="dashboard-shows-the-company-s-main-services-system-only-services-are-hidden-from-a-regular-company",
        details="Dashboard показывает основные сервисы компании. Системные сервисы здесь не показываются обычной компании.. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Dashboard shows the company's main services. System-only services are hidden from a regular company.. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=page.locator("dashboard-service-card[svc-id='grafana']"),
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
        details="Открываем меню пользователя. Здесь находятся сервисы, профиль, компания, календарь, документация, язык, тема и выход.. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Open the user menu. It contains apps, profile, company, calendar, documentation, language, theme, and sign out.. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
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
        details="Пункт с названием компании раскрывает список компаний. Галочка показывает текущую компанию, а Create company создает новую компанию.. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="The company row opens the company list. The checkmark shows the active company, and Create company starts a new company.. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=menu.locator("[data-menu-action='create-company']"),
    )
    await menu.locator("[data-menu-action='apps']").click()
    services_modal = page.locator("platform-services-modal").first
    await expect(services_modal).to_be_visible(timeout=30000)
    await expect(services_modal.locator("[data-service-id='flows']")).to_be_visible(timeout=30000)
    await expect(services_modal.locator("[data-service-id='litserve']")).to_have_count(0)
    await scenario.step(
        "Пункт Apps открывает витрину сервисов. Это быстрый способ перейти в Flows, NetWorkle, RAG, Sync или Documents.",
        page,
        label_en="Apps opens the service launcher. It is a quick way to go to Flows, NetWorkle, RAG, Sync, or Documents.",
        screenshot_name="apps-opens-the-service-launcher-it-is-a-quick-way-to-go-to-flows-networkle-rag-sync-or-documents",
        details="Пункт Apps открывает витрину сервисов. Это быстрый способ перейти в Flows, NetWorkle, RAG, Sync или Documents.. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Apps opens the service launcher. It is a quick way to go to Flows, NetWorkle, RAG, Sync, or Documents.. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=services_modal.locator("[data-service-id='litserve']"),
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
        details="Пункт Profile открывает карточку пользователя: имя, email, роли и действия с аккаунтом.. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Profile opens the user card with name, email, roles, and account actions.. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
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
        details="Нижние пункты меню: Documentation открывает справку, Language меняет язык, Theme переключает тему, Logout выходит из аккаунта.. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="The lower menu items: Documentation opens help, Language changes the locale, Theme switches appearance, and Logout signs out.. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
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
        "Пункт Calendar открывает календарь на весь экран. Модалка не уезжает за край окна и готова к работе.",
        page,
        label_en="Calendar opens the fullscreen calendar. The modal stays inside the viewport and is ready to use.",
        screenshot_name="calendar-opens-the-fullscreen-calendar-the-modal-stays-inside-the-viewport-and-is-ready-to-use",
        details="Пункт Calendar открывает календарь на весь экран. Модалка не уезжает за край окна и готова к работе.. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Calendar opens the fullscreen calendar. The modal stays inside the viewport and is ready to use.. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
