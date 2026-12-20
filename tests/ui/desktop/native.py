"""Запуск настоящего окна Linnex Desktop для native E2E (слой L4).

Бинарник собирается `cargo build -p linnex-agent-app --features e2e`: в нём живёт
embedded W3C WebDriver-сервер (:4445). Приложение работает против настоящего
тестового стека — seam'ы канона desktop.mdc: LINNEX_HOST, LINNEX_CONFIG_DIR,
LINNEX_CREDENTIALS_FILE. Никаких моков: окно настоящее, ядро настоящее, стек настоящий.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import final

import httpx
from filelock import AsyncFileLock, BaseAsyncFileLock

from tests.ui.desktop.webdriver import WebDriver, WebDriverError

REPO_ROOT = Path(__file__).resolve().parents[3]
BINARY = REPO_ROOT / "desktop" / "target" / "debug" / (
    "linnex-agent-app.exe" if sys.platform == "win32" else "linnex-agent-app"
)
WEBDRIVER_PORT = 4445


def native_window_lock() -> BaseAsyncFileLock:
    """The foreground window and keyboard are shared across all checkouts."""
    return AsyncFileLock(Path(tempfile.gettempdir()) / "linnex-desktop-e2e.lock", timeout=600)


@final
class NativeApp:
    """Процесс настоящего окна и WebDriver-сессия к нему."""

    def __init__(
        self, process: subprocess.Popen[bytes], driver: WebDriver, config_dir: Path,
    ) -> None:
        self.process = process
        self.driver = driver
        self.config_dir = config_dir

    def _send_input(self, command: str, **payload: str | float) -> None:
        stream = self.process.stdin
        if stream is None or self.process.poll() is not None:
            raise RuntimeError("Нет активного канала ввода нативного окна")
        _ = stream.write((json.dumps({command: payload}) + "\n").encode())
        stream.flush()

    def bring_to_front(self) -> None:
        """Reactivate the window after an external browser handoff."""
        self._send_input("focus")

    async def focus_window(self) -> None:
        """Wait until the real WebView has regained foreground keyboard focus."""
        self.bring_to_front()
        async with asyncio.timeout(10):
            while await self.driver.execute("return document.hasFocus();") is not True:
                await asyncio.sleep(0.1)

    def click_content(self, x: float, y: float) -> None:
        """CSS pixels from the top left of the web content."""
        self._send_input("click", x=x, y=y)

    def press_key(self, key: str) -> None:
        """Send one physical keystroke through the platform-specific test driver."""
        self._send_input("key", key=key)

    async def close(self) -> None:
        try:
            await self.driver.close()
        finally:
            _stop(self.process)


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.stdin is not None:
        process.stdin.close()
    if process.poll() is not None:
        return
    process.terminate()
    try:
        _ = process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        _ = process.wait(timeout=5)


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
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError(f"WebDriver port {port} is already in use")
    config_dir = tmp_path / "native-config"
    config_dir.mkdir(parents=True, exist_ok=True)
    # A test window can launch real MCP clients. Never let a profile override escape HOME.
    env = {
        **{
            key: value for key, value in os.environ.items()
            if not key.startswith(("CLAUDE_", "ANTHROPIC_", "OPENCODE_", "CODEX_"))
        },
        "OPENCODE_DISABLE_MODELS_FETCH": "1",
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CONFIG_DIR": str(config_dir / ".claude"),
        "CODEX_HOME": str(config_dir / ".codex"),
        "XDG_STATE_HOME": str(config_dir / ".local/state"),
        "XDG_DATA_HOME": str(config_dir / ".local/share"),
        "XDG_CACHE_HOME": str(config_dir / ".cache"),
        # Сайдкар при старте ищет настройки IDE только в отдельном профиле теста.
        "HOME": str(config_dir),
        "XDG_CONFIG_HOME": str(config_dir),
        "USERPROFILE": str(config_dir),
        "APPDATA": str(config_dir),
        "LOCALAPPDATA": str(config_dir),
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
    with (tmp_path / "native.log").open("ab") as log:
        process = subprocess.Popen(  # noqa: S603
            [str(binary)], env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT
        )
    deadline = asyncio.get_running_loop().time() + 60
    last_error: Exception | None = None
    try:
        while asyncio.get_running_loop().time() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"native app умерла сразу, код {process.returncode}")
            try:
                driver = await WebDriver.connect(port=port)
            except (OSError, httpx.HTTPError, RuntimeError, AssertionError) as error:
                last_error = error
                await asyncio.sleep(1)
                continue
            # WebDriver слушает порт раньше, чем WKWebView завершает навигацию.
            # execute/sync при смене документа может потерять свой ответ.
            while True:
                try:
                    _ = await driver.find("companion-shell")
                except (WebDriverError, AssertionError):
                    if asyncio.get_running_loop().time() >= deadline:
                        raise
                    await asyncio.sleep(0.25)
                else:
                    return NativeApp(process, driver, config_dir)
        raise RuntimeError(f"WebDriver-сервер окна не поднялся за 60с: {last_error}")
    except BaseException:
        _stop(process)
        raise
