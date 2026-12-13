"""Updater full-cycle на настоящем окне (слой L4, corners updater.*).

Production-путь целиком: настоящий подписанный бандл проверяет локальный
update-сервер, скачивает артефакт, верифицирует minisign-подпись плагином,
заменяет .app на диске и эмитит `desktop://update-installed` — окно показывает
баннер перезапуска. Мока нет: контролируется только раздача, как в проде.
"""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from tests.ui.desktop.native import start_native_app
from tests.ui.desktop.updater import (
    APP_BUNDLE_NAME,
    UPDATE_TEST_VERSION,
    UpdateServer,
    build_test_bundle,
    compose_update_feed,
    installed_version,
    require_updater_bundle,
)
from tests.ui.desktop.webdriver import WebDriver
from tests.ui.harness import AppUI

pytestmark = [pytest.mark.desktop, pytest.mark.usefixtures("native_window_slot")]


@pytest.fixture(scope="module")
def updater_key() -> Iterator[Path]:
    with TemporaryDirectory() as directory:
        key = Path(directory) / "test.key"
        build_test_bundle(key)
        yield key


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
async def test_native_updater_full_cycle_installs_and_offers_restart(
    frontend_ui: AppUI, tmp_path: Path, updater_key: Path, unused_tcp_port: int
) -> None:
    """Обнаружение → download+verify подписи → install → баннер перезапуска.

    Артефакт подписан тестовым ключом на сборке бандла; подпись верифицирует
    настоящий tauri-plugin-updater. Версия в ленте 99.0.0 — всегда новее бинарника.
    """
    binary = _copy_bundle(tmp_path)
    previous = installed_version(binary)
    assert previous != UPDATE_TEST_VERSION
    serve_dir = tmp_path / "feed"
    _ = serve_dir.mkdir()
    compose_update_feed(serve_dir, key=updater_key)

    with UpdateServer(serve_dir):
        app = await start_native_app(frontend_ui.origin, tmp_path, port=unused_tcp_port, binary=binary)
        try:
            text = await _wait_update_banner(app.driver)
            assert UPDATE_TEST_VERSION in text, f"баннер без версии апдейта: {text}"
            # Процесс жив после install — restart предлагается пользователю, не форсится.
            assert app.process.poll() is None, "приложение умерло после install"
            assert installed_version(binary) == UPDATE_TEST_VERSION
        finally:
            await app.close()

    # Проверяем повторный запуск установленной копии без сервера обновлений.
    reopened = await start_native_app(frontend_ui.origin, tmp_path, port=unused_tcp_port, binary=binary)
    try:
        assert installed_version(binary) == UPDATE_TEST_VERSION
        assert reopened.process.poll() is None
        async with asyncio.timeout(60):
            while not await reopened.driver.execute(
                "return !!document.querySelector('companion-shell')?.shadowRoot?.querySelector('button.cta')"
            ):
                await asyncio.sleep(0.2)
    finally:
        await reopened.close()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_native_updater_rejects_corrupted_signature(
    frontend_ui: AppUI, tmp_path: Path, updater_key: Path, unused_tcp_port: int
) -> None:
    """Битая подпись отклоняется: install не происходит, баннера нет, окно живо."""
    binary = _copy_bundle(tmp_path)
    previous = installed_version(binary)
    assert previous != UPDATE_TEST_VERSION
    serve_dir = tmp_path / "feed"
    _ = serve_dir.mkdir()
    compose_update_feed(
        serve_dir, key=updater_key, signature_override="corrupted-not-a-valid-signature"
    )

    with UpdateServer(serve_dir) as server:
        app = await start_native_app(frontend_ui.origin, tmp_path, port=unused_tcp_port, binary=binary)
        try:
            assert await asyncio.to_thread(server.downloaded.wait, 60), "архив не скачан"
            await asyncio.sleep(5)
            assert await _update_banner_text(app.driver) is None, (
                "битая подпись принята — install случился"
            )
            assert app.process.poll() is None, "окно упало на битой подписи"
            assert installed_version(binary) == previous
        finally:
            await app.close()
