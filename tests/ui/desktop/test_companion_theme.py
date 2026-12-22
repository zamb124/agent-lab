"""Ручной выбор темы окна: переключатель, применение к document, персистентность.

Моков нет вовсе — ходов LLM здесь нет, проверяется только живой shell:
цикл системная → светлая → тёмная, запись в localStorage и восстановление
после перезагрузки окна. Компонентный контракт цикла — browser-спека
`tests/frontend_core/browser/companion/companion-shell.spec.ts`.
"""

from __future__ import annotations

import pytest
from playwright.async_api import expect

from tests.ui.desktop.harness import DesktopBridge, open_companion


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_desktop_theme_override_persists_window_reload(desktop_shell: DesktopBridge) -> None:
    """Переключатель на экране входа и в чате; тёмная тема переживает reload окна."""
    page = desktop_shell.page
    shell = await open_companion(page, desktop_shell)
    html = page.locator("html")

    toggle = shell.locator(".chip.theme")
    await expect(toggle).to_be_visible(timeout=30_000)

    # Первые два клика цикла детерминированы: системная → светлая → тёмная.
    await toggle.click()
    await expect(html).to_have_attribute("data-theme", "light", timeout=10_000)
    await toggle.click()
    await expect(html).to_have_attribute("data-theme", "dark", timeout=10_000)

    # Перезагрузка окна — ручной выбор восстанавливается из localStorage.
    # Locator переживает reload (lazy re-resolve), повторный open_companion не нужен.
    await page.reload()
    await expect(page.locator("html")).to_have_attribute("data-theme", "dark", timeout=30_000)
    await expect(shell.locator(".chip.theme")).to_be_visible(timeout=30_000)

    # Третий клик возвращает системный режим: ключ удаляется, тема снова следует ОС.
    await shell.locator(".chip.theme").click()
    system_theme = await page.evaluate(
        "() => window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'"
    )
    await expect(page.locator("html")).to_have_attribute("data-theme", system_theme, timeout=10_000)
    stored = await page.evaluate("() => window.localStorage.getItem('platform:frontend:companion.theme')")
    assert stored is None, f"system mode must drop the override key, got {stored!r}"
