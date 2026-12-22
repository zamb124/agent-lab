"""Установка Linnex Desktop с публичной страницы продукта без входа в аккаунт."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(60)
@pytest.mark.parametrize(
    ("prefix", "width", "copy_label", "confirmation"),
    [
        ("", 1440, "Скопировать команду", "Команда скопирована"),
        ("en/", 390, "Copy command", "Command copied"),
        ("", 320, "Скопировать команду", "Команда скопирована"),
    ],
)
async def test_desktop_homebrew_install(
    frontend_shell: AppUI,
    ui_page_anonymous: Page,
    prefix: str,
    width: int,
    copy_label: str,
    confirmation: str,
) -> None:
    page = ui_page_anonymous
    # Clipboard API requires a secure context. Chromium treats localhost as trustworthy.
    origin = f"http://localhost:{frontend_shell.spec.port}"
    await page.set_viewport_size({"width": width, "height": 1200})
    await page.goto(f"{origin}/{prefix}products/linnex-agent", wait_until="domcontentloaded")
    downloads = page.locator(".marketing-download")
    command = downloads.locator("figure")
    await expect(command).to_be_visible(timeout=30_000)
    await downloads.scroll_into_view_if_needed()
    await page.evaluate("document.fonts.ready")
    await expect(command.locator("figcaption")).to_contain_text("Homebrew")
    install = "brew install --cask zamb124/linnex/linnex-desktop"
    await expect(command.locator("code")).to_have_text(install)
    await expect(downloads.locator("a[download]")).to_have_count(7)
    await expect(downloads.locator('a[href$=".dmg"]')).to_be_visible()
    assert await downloads.locator("figure, code, a[download]").evaluate_all(
        "(nodes) => nodes.every(el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight)"
    )
    await command.get_by_role("button", name=copy_label, exact=True).click()
    await expect(page.get_by_text(confirmation, exact=True).first).to_be_visible()
    assert await page.evaluate("navigator.clipboard.readText()") == install
