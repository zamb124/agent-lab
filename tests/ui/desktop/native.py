"""Запуск настоящего окна Linnex Desktop для native E2E (слой L4).

Бинарник собирается `cargo build -p linnex-agent-app --features e2e`: в нём живёт
embedded W3C WebDriver-сервер (:4445). Приложение работает против настоящего
тестового стека — seam'ы канона desktop.mdc: LINNEX_HOST, LINNEX_CONFIG_DIR,
LINNEX_CREDENTIALS_FILE. Никаких моков: окно настоящее, ядро настоящее, стек настоящий.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from typing import final

from tests.ui.desktop.webdriver import WebDriver

REPO_ROOT = Path(__file__).resolve().parents[3]
BINARY = REPO_ROOT / "desktop" / "target" / "debug" / "linnex-agent-app"
WEBDRIVER_PORT = 4445


@final
class NativeApp:
    """Процесс настоящего окна и WebDriver-сессия к нему."""

    def __init__(self, process: subprocess.Popen[bytes], driver: WebDriver, config_dir: Path) -> None:
        self.process = process
        self.driver = driver
        self.config_dir = config_dir

    async def close(self) -> None:
        await self.driver.close()
        self.process.terminate()
        try:
            _ = self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            _ = self.process.wait(timeout=5)


async def start_native_app(host: str, tmp_path: Path, *, port: int = WEBDRIVER_PORT) -> NativeApp:
    """Поднимает настоящее окно против тестового стека и ждёт WebDriver-сервер.

    Требование окружения: собранный debug-бинарник с feature e2e. Отсутствие бинарника —
    инфраструктурная ошибка с явной инструкцией, а не молчаливый skip: тест обязан быть
    красным, если движок не собран.
    """
    if not BINARY.exists():
        raise RuntimeError(
            f"native binary не собран: {BINARY}. Выполните: cd desktop && cargo build -p linnex-agent-app --features e2e"
        )
    config_dir = tmp_path / "native-config"
    config_dir.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "LINNEX_HOST": host,
        "LINNEX_CONFIG_DIR": str(config_dir),
        "LINNEX_CREDENTIALS_FILE": str(config_dir / "credentials.json"),
        "TAURI_WEBDRIVER_PORT": str(port),
        # Прокси dev-машины не должны уводить loopback (AGENTS.md § ловушки).
        "HTTP_PROXY": "",
        "HTTPS_PROXY": "",
        "ALL_PROXY": "",
        "NO_PROXY": "*",
    }
    process = subprocess.Popen(  # noqa: S603
        [str(BINARY)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    deadline = asyncio.get_running_loop().time() + 60
    last_error: Exception | None = None
    while asyncio.get_running_loop().time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"native app умерла сразу, код {process.returncode}")
        try:
            driver = await WebDriver.connect(port=port)
        except (OSError, RuntimeError, AssertionError) as error:
            last_error = error
            await asyncio.sleep(1)
            continue
        return NativeApp(process, driver, config_dir)
    process.kill()
    raise RuntimeError(f"WebDriver-сервер окна не поднялся за 60с: {last_error}")
