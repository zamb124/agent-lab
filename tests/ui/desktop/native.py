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

import httpx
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


def kill_leftover_native_apps() -> None:
    """Добивает leftover-инстансы debug-бинарника от прошлых прогонов.

    single-instance plugin держит lock и порт 4445: живой leftover заставляет новый
    инстанс forward+exit, и WebDriver теста никогда не поднимается. Матч строго по
    полному пути debug-бинарника — установленное приложение пользователя (.app bundle
    с другим путём) трогать нельзя.
    """
    binary_str = str(BINARY)
    try:
        output = subprocess.run(  # noqa: S603
            ["ps", "ax", "-o", "pid,command"], capture_output=True, text=True, check=False
        ).stdout
    except OSError:
        return
    for line in output.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        pid_str, command = parts
        tokens = command.split()
        if not tokens:
            continue
        # Бандл-копии updater-тестов живут в pytest tmp и держат тот же lock/порт;
        # установленное приложение пользователя — /Applications, не pytest-овский путь.
        is_debug_binary = tokens[0] == binary_str
        is_pytest_bundle = tokens[0].endswith(".app/Contents/MacOS/linnex-agent-app") and (
            "pytest" in tokens[0] or "/tmp/" in tokens[0]
        )
        if not is_debug_binary and not is_pytest_bundle:
            continue
        try:
            pid = int(pid_str)
        except ValueError:
            continue
        if pid == os.getpid():
            continue
        try:
            os.kill(pid, 9)
        except (ProcessLookupError, PermissionError):
            pass


async def start_native_app(
    host: str, tmp_path: Path, *, port: int = WEBDRIVER_PORT, binary: Path = BINARY
) -> NativeApp:
    """Поднимает настоящее окно против тестового стека и ждёт WebDriver-сервер.

    Требование окружения: собранный debug-бинарник с feature e2e. Отсутствие бинарника —
    инфраструктурная ошибка с явной инструкцией, а не молчаливый skip: тест обязан быть
    красным, если движок не собран.
    """
    if binary == BINARY:
        # e2e и non-e2e сборки пишут в один путь: любой чужой cargo build затирает
        # WebDriver-фичу. Инкрементальная пересборка тёплая — тест самовосстанавливается.
        build = await asyncio.create_subprocess_exec(
            "cargo", "build", "--locked", "-p", "linnex-agent-app", "--features", "e2e", cwd=REPO_ROOT / "desktop"
        )
        if await build.wait() != 0:
            raise RuntimeError("cargo build -p linnex-agent-app --features e2e failed")
    if not binary.exists():
        raise RuntimeError(
            f"native binary не собран: {binary}. Выполните: cd desktop && cargo build -p linnex-agent-app --features e2e"
        )
    kill_leftover_native_apps()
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
        [str(binary)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    deadline = asyncio.get_running_loop().time() + 60
    last_error: Exception | None = None
    while asyncio.get_running_loop().time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"native app умерла сразу, код {process.returncode}")
        try:
            driver = await WebDriver.connect(port=port)
        except (OSError, httpx.HTTPError, RuntimeError, AssertionError) as error:
            last_error = error
            await asyncio.sleep(1)
            continue
        return NativeApp(process, driver, config_dir)
    process.kill()
    raise RuntimeError(f"WebDriver-сервер окна не поднялся за 60с: {last_error}")
