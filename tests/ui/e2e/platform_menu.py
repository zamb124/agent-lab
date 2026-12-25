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


def language_button(menu: Locator, locale: Literal["ru", "en"]) -> Locator:
    name = {"ru": "Русский", "en": "English"}[locale]
    return menu.locator('[data-menu-action="language"]').get_by_role("button", name=name, exact=True)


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
