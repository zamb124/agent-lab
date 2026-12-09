"""Окно Linnex Desktop в Playwright: мок `window.__TAURI__` поверх настоящего ядра.

Команды, которые в приложении исполняет Rust, мок пересылает драйверу ядра
`desktop/crates/linnex-core/examples/core_stdio.rs` (JSON Lines): вход через настоящую
страницу `/desktop-auth`, сессия, рабочая папка, агенты, волны локальных инструментов,
подтверждения и подхват волн браузера проходят через linnex-core. Окно и трей (подписи,
перезапуск, режим подтверждений в памяти) мок держит сам, как `AppState` приложения.
Набор команд мока сверяет гейт `scripts/gates/desktop/ipc_contract.py`.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

from playwright.async_api import Locator, Page, expect

from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.types import JsonObject, JsonValue, require_json_object

REPO_ROOT = Path(__file__).resolve().parents[3]
DESKTOP = REPO_ROOT / "desktop"
DEVICE_NAME = "Linnex Desktop · e2e · playwright"
APPROVAL_EVENT = "desktop://approval-request"
PERMISSION_MODE_EVENT = "desktop://permission-mode"
LOGIN_TIMEOUT_SECONDS = 120
_PROXY_VARIABLES = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"}

MOCK_TAURI_JS = r"""
(() => {
    const listeners = new Map();
    window.__linnex_desktop_test = {
        emit(event, payload) {
            for (const handler of listeners.get(event) ?? []) handler({ payload });
        },
    };
    window.__TAURI__ = {
        core: {
            invoke: async (cmd, args = {}) => {
                switch (cmd) {
                    case 'get_session':
                    case 'login':
                    case 'logout':
                    case 'get_device_name':
                    case 'get_workspace':
                    case 'pick_workspace_folder':
                    case 'get_permission_mode':
                    case 'set_permission_mode':
                    case 'execute_local_tools':
                    case 'resolve_approval':
                    case 'list_agents':
                    case 'set_tray_labels':
                    case 'restart_app': {
                        const reply = JSON.parse(await window.__linnex_ipc(cmd, JSON.stringify(args)));
                        if ('error' in reply) throw reply.error;
                        return reply.ok;
                    }
                    default:
                        throw new Error(`unknown IPC command ${cmd}`);
                }
            },
        },
        event: {
            listen: async (event, handler) => {
                const handlers = listeners.get(event) ?? new Set();
                handlers.add(handler);
                listeners.set(event, handlers);
                return () => handlers.delete(handler);
            },
        },
    };
})();
"""


class CoreError(RuntimeError):
    """Ошибка ядра: окно получает её как отказ IPC, как от Rust."""


async def build_core_driver() -> Path:
    process = await asyncio.create_subprocess_exec(
        "cargo", "build", "--locked", "-p", "linnex-core", "--example", "core_stdio", cwd=DESKTOP
    )
    if await process.wait() != 0:
        raise RuntimeError("cargo build --example core_stdio failed")
    suffix = ".exe" if os.name == "nt" else ""
    return DESKTOP / "target" / "debug" / "examples" / f"core_stdio{suffix}"


class CoreDriver:
    """Процесс `core_stdio`: запросы по одному; строки `approval`/`open_url` приходят во время запроса."""

    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self._process = process
        self._lock = asyncio.Lock()

    @classmethod
    async def start(cls, home: Path) -> CoreDriver:
        env = {
            key: value for key, value in os.environ.items() if key.upper() not in _PROXY_VARIABLES
        }
        env["NO_PROXY"] = "*"
        env["LINNEX_CREDENTIALS_FILE"] = str(home / "credentials.json")
        env["LINNEX_CONFIG_DIR"] = str(home / "config")
        process = await asyncio.create_subprocess_exec(
            str(await build_core_driver()),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            env=env,
        )
        return cls(process)

    def _write(self, payload: JsonObject) -> None:
        stdin = self._process.stdin
        if stdin is None:
            raise RuntimeError("core driver stdin is closed")
        stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))

    async def _read(self) -> JsonObject:
        stdout = self._process.stdout
        if stdout is None:
            raise RuntimeError("core driver stdout is closed")
        line = await stdout.readline()
        if not line:
            raise RuntimeError(f"core driver exited with {await self._process.wait()}")
        return require_json_object(json.loads(line), "core driver line")

    async def call(
        self,
        payload: JsonObject,
        interact: Callable[[JsonObject], Awaitable[JsonObject | None]] | None = None,
    ) -> JsonValue:
        async with self._lock:
            self._write(payload)
            while True:
                message = await self._read()
                if "ok" in message:
                    return message["ok"]
                if "error" in message:
                    raise CoreError(str(message["error"]))
                if interact is None:
                    raise RuntimeError(
                        f"core driver asked for interaction outside a wave: {message}"
                    )
                reply = await interact(message)
                if reply is not None:
                    self._write(reply)

    async def close(self) -> None:
        stdin = self._process.stdin
        if stdin is not None:
            stdin.close()
        _ = await self._process.wait()


class DesktopBridge:
    """IPC окна: команды ядра — драйверу, окно и трей — в памяти, как `AppState` приложения."""

    def __init__(
        self,
        page: Page,
        driver: CoreDriver,
        *,
        host: str,
        workspace: Path,
        approve_login: Callable[[str], Awaitable[None]],
    ) -> None:
        self.page = page
        self.driver = driver
        self.host = host
        self.workspace = workspace
        self.permission_mode = "ask"
        self.tray_labels: tuple[str, str] | None = None
        self.restarted = False
        self.approval_requests: list[JsonObject] = []
        self._approve_login = approve_login
        self._decisions: dict[str, asyncio.Future[str]] = {}

    async def handle(self, command: str, args_json: str) -> str:
        args = require_json_object(json.loads(args_json), f"{command} args")
        try:
            value = await self._dispatch(command, args)
        except CoreError as error:
            return json.dumps({"error": str(error)}, ensure_ascii=False)
        return json.dumps({"ok": value}, ensure_ascii=False)

    async def _dispatch(self, command: str, args: JsonObject) -> JsonValue:
        match command:
            case "get_session":
                return await self.driver.call({"op": "session"})
            case "login":
                return await self.driver.call(
                    {
                        "op": "login",
                        "host": self.host,
                        "device_name": DEVICE_NAME,
                        "timeout_secs": LOGIN_TIMEOUT_SECONDS,
                    },
                    self._interact,
                )
            case "logout":
                return await self.driver.call({"op": "logout"})
            case "get_device_name":
                return DEVICE_NAME
            case "get_workspace":
                return await self.driver.call({"op": "workspace"})
            case "pick_workspace_folder":
                return await self.driver.call({"op": "set_workspace", "path": str(self.workspace)})
            case "get_permission_mode":
                return self.permission_mode
            case "set_permission_mode":
                self.permission_mode = str(args["mode"])
                return None
            case "execute_local_tools":
                reply = require_json_object(
                    await self.driver.call(
                        {
                            "op": "wave",
                            "flow_id": args["flowId"],
                            "context_id": args["contextId"],
                            "permission_mode": self.permission_mode,
                            "calls": args["calls"],
                        },
                        self._interact,
                    ),
                    "wave reply",
                )
                await self._sync_permission_mode(str(reply["permission_mode"]))
                return reply["results"]
            case "resolve_approval":
                self._decisions.pop(str(args["toolCallId"])).set_result(str(args["decision"]))
                return None
            case "list_agents":
                return await self.driver.call({"op": "list_agents"})
            case "set_tray_labels":
                self.tray_labels = (str(args["open"]), str(args["quit"]))
                return None
            case "restart_app":
                self.restarted = True
                return None
            case _:
                raise CoreError(f"unknown IPC command {command}")

    async def dispatch_pending(self) -> int:
        """Один проход фонового цикла приложения: волны сессий браузера без исполнителя."""
        reply = require_json_object(
            await self.driver.call(
                {
                    "op": "dispatch_pending",
                    "device_name": DEVICE_NAME,
                    "permission_mode": self.permission_mode,
                },
                self._interact,
            ),
            "dispatch reply",
        )
        await self._sync_permission_mode(str(reply["permission_mode"]))
        dispatched = reply["dispatched"]
        if not isinstance(dispatched, int):
            raise RuntimeError(f"dispatch_pending: dispatched must be int, got {dispatched!r}")
        return dispatched

    async def _sync_permission_mode(self, mode: str) -> None:
        if mode == self.permission_mode:
            return
        self.permission_mode = mode
        _ = await self.page.evaluate(
            "([event, payload]) => window.__linnex_desktop_test.emit(event, payload)",
            [PERMISSION_MODE_EVENT, mode],
        )

    async def _interact(self, message: JsonObject) -> JsonObject | None:
        if "approval" in message:
            request = require_json_object(message["approval"], "approval")
            decision: asyncio.Future[str] = asyncio.get_running_loop().create_future()
            self._decisions[str(request["tool_call_id"])] = decision
            self.approval_requests.append(request)
            _ = await self.page.evaluate(
                "([event, payload]) => window.__linnex_desktop_test.emit(event, payload)",
                [APPROVAL_EVENT, request],
            )
            return {"decision": await decision}
        if "open_url" in message:
            await self._approve_login(str(message["open_url"]))
            return None
        raise RuntimeError(f"unexpected core driver line: {message}")


async def open_companion(page: Page, bridge: DesktopBridge) -> Locator:
    """Окно с мостом к ядру; возвращает `companion-shell`."""
    await page.expose_function("__linnex_ipc", bridge.handle)
    await page.add_init_script(MOCK_TAURI_JS)
    _ = await page.goto(
        f"{bridge.host}/static/frontend/companion.html", wait_until="domcontentloaded"
    )
    shell = page.locator("companion-shell")
    await expect(shell).to_be_attached(timeout=20_000)
    return shell


def browser_login_approver(page: Page) -> Callable[[str], Awaitable[None]]:
    """Пользователь в браузере: открывает ссылку входа устройства и подтверждает её."""

    async def approve(url: str) -> None:
        auth_page = await page.context.new_page()
        _ = await auth_page.goto(url, wait_until="domcontentloaded")
        await auth_page.locator("desktop-auth-page platform-button").click()
        await auth_page.wait_for_url("http://127.0.0.1:*/**", timeout=30_000)
        await auth_page.close()

    return approve


def make_mock_workspace() -> Path:
    """Реальная temp-папка «рабочего стола» пользователя с типичными файлами."""
    root = Path(tempfile.mkdtemp(prefix="linnex-desktop-test-"))
    (root / "documents").mkdir()
    (root / "documents" / "отчёт.txt").write_text(
        "Продажи за квартал выросли на 12%.\n", encoding="utf-8"
    )
    (root / "documents" / "notes.md").write_text(
        "# Заметки\n\n- позвонить поставщику\n", encoding="utf-8"
    )
    (root / "data.csv").write_text("sku;qty\nA-1;10\n", encoding="utf-8")
    return root


def cleanup_mock_workspace(root: Path) -> None:
    shutil.rmtree(root)


async def purge_client_tool_dispatch_index() -> None:
    """Снимает записи dispatch-индекса client-tools перед сценарием.

    Зомби-волны упавших прогонов — легитимное durable-состояние (interrupt жив),
    но их записи в индексе не должны подхватываться окном следующего теста:
    исполнение зомби резюмит чужую волну и снимает FIFO очереди MockLLM текущего
    scope — перекрёстное отравление сценариев одного воркера.
    """
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        for key in await redis_client.scan_keys("client_tools:*"):
            await redis_client.delete(key)
    finally:
        await redis_client.close()


async def open_agent_picker(shell: Locator) -> None:
    """После входа окно открывает чат последнего агента (по умолчанию Lara); выбор — кнопкой «Агенты»."""
    agents_button = shell.locator(".bar .chip").first
    await expect(agents_button).to_be_visible(timeout=30_000)
    await agents_button.click()
    await expect(shell.locator(".agent").first).to_be_visible(timeout=15_000)
