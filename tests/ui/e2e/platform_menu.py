from __future__ import annotations

from typing import Literal

from playwright.async_api import Locator, Page, expect


async def open_user_menu(page: Page) -> Locator:
    button = page.locator("platform-user button.user-button").first
    await expect(button).to_be_visible(timeout=30000)
    await button.click()
    menu = page.locator("platform-user .user-menu").first
    await expect(menu).to_be_visible(timeout=30000)
    return menu


async def open_profile(page: Page, *, menu: Locator | None = None) -> Locator:
    if menu is None:
        menu = await open_user_menu(page)
    await menu.locator("[data-menu-action='profile']").click()
    modal = page.locator("platform-user-info-modal")
    await expect(modal).to_be_visible()
    return modal


async def open_received_agreement(modal: Locator, name: str) -> Locator:
    archive = modal.locator("platform-agreement-archive")
    await archive.locator(".archive > summary").click()
    entry = archive.locator(".entry").filter(has_text=name)
    await entry.locator(":scope > summary").click()
    return entry


async def open_mobile_user_menu(page: Page) -> Locator:
    profile = page.locator("platform-bottom-nav .nav-tab").filter(
        has=page.locator("platform-icon[name=user]")
    )
    await profile.click()
    menu = page.locator("platform-service-switcher-sheet")
    await expect(menu).to_be_visible()
    return menu


def language_button(menu: Locator, locale: Literal["ru", "en"]) -> Locator:
    name = {"ru": "Русский", "en": "English"}[locale]
    return menu.locator('[data-menu-action="language"]').get_by_role(
        "button", name=name, exact=True
    )


async def select_language(menu: Locator, locale: Literal["ru", "en"]) -> None:
    button = language_button(menu, locale)
    await button.click()
    await expect(button).to_have_attribute("aria-pressed", "true")


async def select_settings_section(settings: Locator, title: str) -> None:
    """The settings container switches from tabs to a picker below 1100px."""
    picker = settings.locator("platform-field.settings-sections")
    if await picker.is_visible():
        await picker.locator("input").fill(title)
        await picker.locator("li.enum-option").filter(has_text=title).click()
    else:
        await settings.locator("button.tab").filter(has_text=title).click()
