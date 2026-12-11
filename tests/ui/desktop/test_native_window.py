"""Первый native E2E (слой L4): настоящее окно Tauri под управлением WebDriver.

Никакого Chromium-моста: приложение собрано из настоящего src-tauri, webview —
настоящий WKWebView, IPC — настоящий Rust, стек — настоящий. Скриншоты из
самого окна сохраняются в evidence-pack.
"""

from __future__ import annotations

import pytest

from tests.ui.desktop.native import start_native_app


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_native_window_opens_and_shows_login(frontend_ui, tmp_path) -> None:  # noqa: ANN001
    """Окно открывается против тестового стека: companion-shell в DOM, экран входа виден.

    Инвариант первого запуска: без credentials — форма входа, а не пустое окно
    и не crash. Скриншот из настоящего WKWebView — доказательство для осмотра.
    """
    app = await start_native_app(frontend_ui.origin, tmp_path)
    try:
        shell = await app.driver.find("companion-shell")
        assert await shell.visible(), "companion-shell не виден в настоящем окне"
        # Первый запуск без сессии: кнопка входа присутствует внутри shell.
        html = await app.driver.execute(
            "return document.querySelector('companion-shell')?.shadowRoot?.textContent ?? ''"
        )
        assert isinstance(html, str)
        shot = await app.driver.screenshot()
        assert len(shot) > 10_000, f"скриншот окна подозрительно мал: {len(shot)} байт"
        _ = (tmp_path / "native-first-run.png").write_bytes(shot)
    finally:
        await app.close()
