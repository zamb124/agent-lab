"""Первый native E2E (слой L4): настоящее окно Tauri под управлением WebDriver.

Никакого Chromium-моста: приложение собрано из настоящего src-tauri, webview —
настоящий WKWebView, IPC — настоящий Rust, стек — настоящий. Скриншоты из
самого окна сохраняются в evidence-pack.
"""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from tests.ui.desktop.native import start_native_app
from tests.ui.desktop.webdriver import WebDriver, WebDriverElement
from tests.ui.harness import AppUI


async def _wait_element(driver: WebDriver, selector: str, timeout: float = 30.0) -> WebDriverElement:
    """Окно рендерит companion не мгновенно: poll до появления элемента в DOM."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        try:
            return await driver.find(selector)
        except Exception:
            if asyncio.get_running_loop().time() > deadline:
                raise
            await asyncio.sleep(0.5)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_native_window_opens_and_shows_login(frontend_ui: AppUI, tmp_path: Path) -> None:
    """Окно открывается против тестового стека: companion-shell в DOM, экран входа виден.

    Инвариант первого запуска: без credentials — форма входа, а не пустое окно
    и не crash. Скриншот из настоящего WKWebView — доказательство для осмотра.
    """
    app = await start_native_app(frontend_ui.origin, tmp_path)
    try:
        shell = await _wait_element(app.driver, "companion-shell")
        assert await shell.visible(), "companion-shell не виден в настоящем окне"
        # WKWebView может вернуть однотонный PNG уже после появления shell в DOM.
        async with asyncio.timeout(30):
            while True:
                ready = await app.driver.execute("""
                    const root = document.querySelector('companion-shell')?.shadowRoot;
                    const login = root?.querySelector('.center h1 ~ button.cta:enabled');
                    return !!(login?.innerText.trim() && login.offsetWidth && login.offsetHeight
                        && root.querySelector('.center img')?.naturalWidth && document.fonts.status === 'loaded');
                """)
                if ready is True:
                    shot = await app.driver.screenshot()
                    with Image.open(BytesIO(shot)) as frame:
                        if frame.convert("RGB").getcolors(maxcolors=1) is None:
                            _ = (tmp_path / "native-first-run.png").write_bytes(shot)
                            break
                await asyncio.sleep(0.25)
    finally:
        await app.close()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_native_close_hides_to_tray_and_second_instance_forwards(frontend_ui: AppUI, tmp_path: Path) -> None:
    """Инвариант 6 desktop.mdc: закрытие прячет в трей, второй запуск — то же окно.

    Сквозная проверка на настоящем окне: close-запрос через WebDriver проходит
    production-путь CloseRequested (hide-to-tray в lifecycle.rs) — процесс жив,
    webview жив. Повторный запуск бинарника — forward+exit single-instance плагина:
    процесс-дублёр умирает сам за секунды, первый инстанс продолжает отвечать.
    """
    import os
    import subprocess

    from tests.ui.desktop.native import BINARY

    app = await start_native_app(frontend_ui.origin, tmp_path)
    try:
        shell = await _wait_element(app.driver, "companion-shell")
        assert await shell.visible(), "companion-shell не виден до закрытия"

        # Close-запрос — production-путь: CloseRequested handler прячет окно в трей.
        # Плагин отвечает успехом с живым handle «main»: close предотвращён hide'ом.
        try:
            _ = await app.driver.cmd("DELETE", "/window", None)
        except (AssertionError, RuntimeError):
            # Таймаут ожидания destroy тоже допустим: hide не разрушает webview.
            pass

        # Процесс жив — приложение в трее, не вышло.
        assert app.process.poll() is None, "приложение умерло при закрытии окна — hide-to-tray сломан"

        # Webview жив и отвечает — окно скрыто, не разрушено.
        alive = await app.driver.execute("return 'alive'")
        assert alive == "alive"

        # Второй запуск: single-instance forward+exit — дублёр обязан умереть сам.
        env = {
            **os.environ,
            "LINNEX_HOST": frontend_ui.origin,
            "LINNEX_CONFIG_DIR": str(tmp_path / "native-config-2"),
            "LINNEX_CREDENTIALS_FILE": str(tmp_path / "native-config-2" / "credentials.json"),
            "HTTP_PROXY": "",
            "HTTPS_PROXY": "",
            "NO_PROXY": "*",
        }
        second = subprocess.Popen(  # noqa: S603
            [str(BINARY)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        try:
            _ = second.wait(timeout=15)
            assert second.returncode is not None, "второй инстанс завершился без кода"
        except subprocess.TimeoutExpired:
            second.kill()
            raise AssertionError("второй инстанс не умер за 15с — single-instance forward+exit сломан")

        # Первый инстанс продолжает отвечать — то же окно, а не новое.
        assert app.process.poll() is None
        still_alive = await app.driver.execute("return 'alive'")
        assert still_alive == "alive"
    finally:
        await app.close()

