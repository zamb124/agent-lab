"""Updater full-cycle на настоящем окне (слой L4, corners updater.*).

Production-путь целиком: настоящий подписанный бандл проверяет локальный
update-сервер, скачивает артефакт, верифицирует minisign-подпись плагином,
заменяет .app на диске и эмитит `desktop://update-installed` — окно показывает
баннер перезапуска. Мока нет: контролируется только раздача, как в проде.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.ui.desktop.native import start_native_app
from tests.ui.harness import AppUI
from tests.ui.desktop.webdriver import WebDriver
from tests.ui.desktop.updater import (
    APP_BUNDLE_NAME,
    UPDATE_TEST_VERSION,
    UpdateServer,
    compose_update_feed,
    require_updater_bundle,
)

pytestmark = [pytest.mark.desktop]


BANNER_QUERY = (
    "const shell = document.querySelector('companion-shell');"
    "if (!shell || !shell.shadowRoot) return null;"
    "const banner = shell.shadowRoot.querySelector('.banner.update');"
    "if (!banner) return null;"
    "const rect = banner.getBoundingClientRect();"
    "return rect.height > 0 ? banner.textContent.trim() : null;"
)


async def _update_banner_text(driver: WebDriver) -> str | None:
    """Текст баннера обновления в shadowRoot shell'а — WebDriver CSS не пирсит shadow."""
    value = await driver.execute(f"return (function(){{{BANNER_QUERY}}})()")
    return value if isinstance(value, str) else None


async def _wait_update_banner(driver: WebDriver, timeout: float = 150.0) -> str:
    """Баннер перезапуска появляется после реального download+install цикла."""
    import asyncio

    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        text = await _update_banner_text(driver)
        if text:
            return text
        await asyncio.sleep(2)
    raise AssertionError("баннер обновления не появился — full-cycle updater не сработал")


def _copy_bundle(tmp_path: Path) -> Path:
    """Бандл копируется: install перезаписывает .app, репозиторный бандл не трогаем.

    Путь обязан быть resolved: tauri-plugin-updater отказывает при symlink в
    current_exe (macOS /var и /tmp — symlink'и), pytest tmp_path разрешаем явно.
    """
    source = require_updater_bundle()
    target = tmp_path.resolve() / APP_BUNDLE_NAME
    _ = shutil.copytree(source, target)
    return target / "Contents" / "MacOS" / "linnex-agent-app"


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_native_updater_full_cycle_installs_and_offers_restart(frontend_ui: AppUI, tmp_path: Path) -> None:
    """Обнаружение → download+verify подписи → install → баннер перезапуска.

    Артефакт подписан тестовым ключом на сборке бандла; подпись верифицирует
    настоящий tauri-plugin-updater. Версия в ленте 99.0.0 — всегда новее бинарника.
    """
    binary = _copy_bundle(tmp_path)
    serve_dir = tmp_path / "feed"
    _ = serve_dir.mkdir()
    compose_update_feed(serve_dir)

    with UpdateServer(serve_dir):
        app = await start_native_app(frontend_ui.origin, tmp_path, binary=binary)
        try:
            text = await _wait_update_banner(app.driver)
            assert UPDATE_TEST_VERSION in text, f"баннер без версии апдейта: {text}"
            # Процесс жив после install — restart предлагается пользователю, не форсится.
            assert app.process.poll() is None, "приложение умерло после install"
        finally:
            await app.close()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_native_updater_rejects_corrupted_signature(frontend_ui: AppUI, tmp_path: Path) -> None:
    """Битая подпись отклоняется: install не происходит, баннера нет, окно живо."""
    binary = _copy_bundle(tmp_path)
    serve_dir = tmp_path / "feed"
    _ = serve_dir.mkdir()
    compose_update_feed(serve_dir, signature_override="corrupted-not-a-valid-signature")

    with UpdateServer(serve_dir):
        app = await start_native_app(frontend_ui.origin, tmp_path, binary=binary)
        try:
            # Даём полному циклу проверки отыграть: download происходит, verify падает.
            import asyncio

            await asyncio.sleep(20)
            assert await _update_banner_text(app.driver) is None, "битая подпись принята — install случился"
            assert app.process.poll() is None, "окно упало на битой подписи"
        finally:
            await app.close()
