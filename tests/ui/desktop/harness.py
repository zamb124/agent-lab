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
import re
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from playwright.async_api import Locator, Page, expect

from apps.flows.src.models.client_tool_wave import ClientToolWave, ClientToolWaveCloseReason
from core.clients.llm.mock import MockLLMQueuedResponse, setup_mock_responses_redis
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.types import JsonObject, JsonValue, require_json_object
from tests.ui.desktop.evidence import CoreTrafficLogger
from tests.ui.e2e_worker import ui_e2e_test_scope

REPO_ROOT = Path(__file__).resolve().parents[3]
DESKTOP = REPO_ROOT / "desktop"
APPROVAL_EVENT = "desktop://approval-request"
APPROVAL_EXPIRED_EVENT = "desktop://approval-expired"
PERMISSION_MODE_EVENT = "desktop://permission-mode"
SESSION_EXPIRED_EVENT = "desktop://session-expired"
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
                    case 'revoke_workspace':
                    case 'workspace_repository':
                    case 'pick_workspace_folder':
                    case 'get_permission_mode':
                    case 'set_permission_mode':
                    case 'cancel_local_tools':
                    case 'execute_local_tools':
                    case 'resolve_approval':
                    case 'mcp_clients':
                    case 'manage_mcp':
                    case 'connect_mcp':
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

A2A_PROBE_JS = r"""
(() => {
    const entries = [];
    const shorten = (value, depth = 0) => {
        if (typeof value === 'string') return value.length > 180 ? `${value.slice(0, 180)}…` : value;
        if (value === null || typeof value !== 'object') return value;
        if (depth >= 4) return Array.isArray(value) ? `[array:${value.length}]` : '[object]';
        if (Array.isArray(value)) return value.slice(0, 12).map((item) => shorten(item, depth + 1));
        const output = {};
        for (const [key, item] of Object.entries(value).slice(0, 24)) output[key] = shorten(item, depth + 1);
        return output;
    };
    window.__linnex_a2a_probe = entries;
    document.addEventListener('flow-ui-a2a-frame', (event) => {
        const detail = event.detail ?? {};
        entries.push({
            kind: 'frame',
            at: Math.round(performance.now()),
            contextId: detail.contextId ?? null,
            frame: shorten(detail.frame),
        });
    }, true);
    document.addEventListener('flow-ui-error', (event) => {
        const detail = event.detail ?? {};
        const error = detail.error;
        entries.push({
            kind: 'error',
            at: Math.round(performance.now()),
            error: error instanceof Error ? `${error.name}: ${error.message}` : String(error),
        });
    }, true);
    for (const name of ['flow-ui-submit-start', 'flow-ui-submit-end']) {
        document.addEventListener(name, (event) => {
            entries.push({ kind: name, at: Math.round(performance.now()), detail: shorten(event.detail ?? {}) });
        }, true);
    }
})();
"""


async def a2a_probe_entries(page: Page) -> list[JsonObject]:
    """Компактный журнал A2A-кадров, собранный test-only listener'ом в странице."""
    value = cast(object, await page.evaluate("() => window.__linnex_a2a_probe ?? []"))
    if not isinstance(value, list):
        raise RuntimeError(f"a2a probe must be a list, got {value!r}")
    entries = cast(list[object], value)
    return [require_json_object(entry, "a2a probe entry") for entry in entries]


class CoreError(RuntimeError):
    """Ошибка ядра: окно получает её как отказ IPC, как от Rust.

    `kind` — машинная классификация типизированного конверта (`unauthorized` и т.д.),
    тесты assert'ят вид, а не подстроки сообщения.
    """

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(f"{kind}: {message}")
        self.kind: str = kind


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

    def __init__(
        self,
        process: asyncio.subprocess.Process,
        traffic: CoreTrafficLogger | None = None,
    ) -> None:
        self._process: asyncio.subprocess.Process = process
        self._lock: asyncio.Lock = asyncio.Lock()
        self._traffic: CoreTrafficLogger | None = traffic
        self.credentials_file: Path | None = None

    @classmethod
    async def start(cls, home: Path, *, origin: str, traffic: CoreTrafficLogger | None = None) -> CoreDriver:
        hostname = urlsplit(origin).hostname
        if not hostname:
            raise ValueError("Desktop test origin must have a host")
        env = {
            key: value for key, value in os.environ.items() if key.upper() not in _PROXY_VARIABLES
        }
        env["NO_PROXY"] = "*"
        env["LINNEX_CREDENTIALS_FILE"] = str(home / "credentials.json")
        credentials_file = home / "credentials.json"
        env["LINNEX_CONFIG_DIR"] = str(home / "config")
        # Дедлайн карточки production — 300s (host.rs); тест сжимает до 5s: отвечающие
        # тесты решают за миллисекунды, expiry-корнер не ждёт пять минут.
        env["LINNEX_APPROVAL_TIMEOUT_SECS"] = "5"
        # Grace-окно подхвата self-bound волн: production 30s (routing.rs); тест сжимает
        # до 5s — двадцать итераций pump'а, shell-driven claim успевает с запасом.
        env["LINNEX_PUMP_GRACE_SECS"] = "5"
        process = await asyncio.create_subprocess_exec(
            str(await build_core_driver()),
            hostname,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            env=env,
        )
        driver = cls(process, traffic)
        driver.credentials_file = credentials_file
        return driver

    def _write(self, payload: JsonObject) -> None:
        stdin = self._process.stdin
        if stdin is None:
            raise RuntimeError("core driver stdin is closed")
        if self._traffic is not None:
            self._traffic.log("out", payload)
        stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))

    async def _read(self) -> JsonObject:
        stdout = self._process.stdout
        if stdout is None:
            raise RuntimeError("core driver stdout is closed")
        line = await stdout.readline()
        if not line:
            raise RuntimeError(f"core driver exited with {await self._process.wait()}")
        message = require_json_object(cast(object, json.loads(line)), "core driver line")
        if self._traffic is not None:
            self._traffic.log("in", message)
        return message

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
                    error = message["error"]
                    if isinstance(error, dict):
                        raise CoreError(str(error.get("kind", "unknown")), str(error.get("message", "")))
                    raise CoreError("unknown", str(error))
                if interact is None:
                    raise RuntimeError(
                        f"core driver asked for interaction outside a wave: {message}"
                    )
                try:
                    reply = await interact(message)
                except Exception:
                    # An abandoned login/approval still owns the next line. Do not let
                    # another IPC request consume it or block teardown for two minutes.
                    await self.terminate()
                    raise
                if reply is not None:
                    self._write(reply)

    def write_interaction(self, payload: JsonObject) -> None:
        """Запись ответа на interaction (решение карточки) вне lock'а запроса.

        Lock защищает спаривание запрос/ответ команд; строка решения — протокольный
        ответ на уже прочитанную строку approval: драйвер ждёт именно её, конкурентных
        записей быть не может (волна исполняет вызовы по одному). Блокировать цикл
        чтения ожиданием клика пользователя нельзя: строка approval_expired приходит
        тем же потоком — inline-ожидание было бы взаимной блокировкой.
        """
        self._write(payload)

    async def terminate(self) -> None:
        if self._process.returncode is None:
            self._process.terminate()
            _ = await self._process.wait()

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
        device_name: str,
        approve_login: Callable[[str], Awaitable[None]],
    ) -> None:
        self.page: Page = page
        self.driver: CoreDriver = driver
        self.host: str = host
        self.workspace: Path = workspace
        self.project_folders: dict[str, Path] = {}
        self.device_name: str = device_name
        # Имя, которое shell декларирует в metadata хода. None — shell как plain browser:
        # волна паркуется unbound и подхватывается pump'ом любой машины пользователя.
        self.shell_device_name: str | None = device_name
        self.permission_mode: str = "ask"
        self.login_timeout_secs: int = LOGIN_TIMEOUT_SECONDS
        self.tray_labels: tuple[str, str] | None = None
        self.restarted: bool = False
        self.approval_requests: list[JsonObject] = []
        self.console_messages: list[str] = []
        self.console_allowlist: list[re.Pattern[str]] = [
            # Шум окружения harness, не поведение продукта: companion.html отдаётся
            # статикой платформы без service worker и без части ассетов SPA.
            re.compile(r"bad HTTP response code \(404\)"),
            re.compile(r"Failed to register a ServiceWorker"),
        ]
        self._approve_login: Callable[[str], Awaitable[None]] = approve_login
        self._decisions: dict[str, asyncio.Future[str]] = {}
        self._pump_task: asyncio.Task[None] | None = None
        self._signed_in: bool = False
        self.traffic_logger: CoreTrafficLogger | None = None
        # Режим — сериализованный ресурс: в ядре приложения события обрабатываются
        # строго по очереди. Без lock pump-итерация со стale-снимком режима откатывает
        # законный allow_all после approve_always (см. журнал плана — клоббер баннера).
        self._wave_lock: asyncio.Lock = asyncio.Lock()
        self.execution_offline: bool = False
        self.execution_interrupted: asyncio.Event = asyncio.Event()
        self.resume_ipc: asyncio.Event = asyncio.Event()
        self.resume_ipc.set()

    def set_execution_offline(self, offline: bool) -> None:
        """Chaos-рубильник исполнения: машина пользователя потеряла сеть.

        В production офлайн-машина не получает interrupt (стрим мёртв) и ничего не
        исполняет — server state не трогается, волна ждёт pump. В harness браузер
        играет чужое устройство с прямым каналом, поэтому разрыв эмулируется отказом
        самого исполнения: client-side ошибка без commit — ровно тот же server-side
        эффект молчащей машины.
        """
        if offline:
            self.execution_interrupted.clear()
        self.execution_offline = offline

    def rewrite_credentials_host(self, driver_host: str) -> None:
        """Перебивает host в credentials драйвера — последующий трафик ядра идёт на driver_host.

        Chaos-рубильник: логин выполняется против настоящего host (cookie-сессия браузера
        привязана к origin), затем host переписывается на контролируемый прокси — ядро
        читает credentials на каждый dispatch (`PlatformConnection::stored`), перебивка
        действует немедленно без перезапуска. Ключ API не привязан к host: платформа та же.
        """
        credentials_file = self.driver.credentials_file
        if credentials_file is None or not credentials_file.exists():
            raise RuntimeError("rewrite_credentials_host: credentials отсутствуют — логин ещё не выполнен")
        credentials = require_json_object(
            cast(object, json.loads(credentials_file.read_text(encoding="utf-8"))), "credentials"
        )
        credentials["host"] = driver_host
        _ = credentials_file.write_text(json.dumps(credentials, ensure_ascii=False), encoding="utf-8")

    def allow_console_error(self, pattern: str) -> None:
        """Разрешает конкретную console error — regex с осмысленной причиной в тесте."""
        self.console_allowlist.append(re.compile(pattern))

    def unexpected_console_errors(self) -> list[str]:
        return [
            message
            for message in self.console_messages
            if not any(pattern.search(message) for pattern in self.console_allowlist)
        ]

    async def handle(self, command: str, args_json: str) -> str:
        args = require_json_object(cast(object, json.loads(args_json)), f"{command} args")
        try:
            value = await self._dispatch(command, args)
        except CoreError as error:
            self._log_shell(command, {"error": str(error)})
            return json.dumps({"error": {"kind": error.kind, "message": str(error)}}, ensure_ascii=False)
        except Exception as error:  # noqa: BLE001 — неожиданное тоже в журнал, потом raise
            self._log_shell(command, {"error": f"unexpected: {type(error).__name__}: {error}"})
            raise
        self._log_shell(command, {"ok": True})
        return json.dumps({"ok": value}, ensure_ascii=False)

    def _log_shell(self, command: str, outcome: JsonObject) -> None:
        """Журнал IPC-команд окна — без этого виден только driver-трафик ниже."""
        logger = self.traffic_logger
        if logger is not None:
            logger.log("shell", {"command": command, **outcome})

    async def _dispatch(self, command: str, args: JsonObject) -> JsonValue:
        match command:
            case "get_session":
                return await self.driver.call({"op": "session"})
            case "login":
                credentials = await self.driver.call(
                    {
                        "op": "login",
                        "host": self.host,
                        "device_name": self.device_name,
                        "timeout_secs": self.login_timeout_secs,
                    },
                    self._interact,
                )
                self._signed_in = True
                return credentials
            case "logout":
                self._signed_in = False
                return await self.driver.call({"op": "logout"})
            case "get_device_name":
                return self.shell_device_name
            case "get_workspace":
                return await self.driver.call({"op": "workspace", "project_id": args.get("projectId")})
            case "pick_workspace_folder":
                project = args.get("projectId")
                folder = self.project_folders.get(str(project), self.workspace)
                return await self.driver.call({"op": "set_workspace", "path": str(folder), "project_id": project})
            case "revoke_workspace":
                _ = await self.driver.call({
                    "op": "revoke_workspace", "project_id": args.get("projectId"), "revision": args["revision"],
                })
                self.permission_mode = "ask"
                return None
            case "workspace_repository":
                return await self.driver.call({
                    "op": "workspace_repository", "project_id": args.get("projectId"),
                    "revision": args["revision"], "action": args["action"],
                })
            case "get_permission_mode":
                return self.permission_mode
            case "set_permission_mode":
                self.permission_mode = str(args["mode"])
                return None
            case "cancel_local_tools":
                self.driver.write_interaction({"cancel_lease": args["leaseId"]})
                return None
            case "execute_local_tools":
                if self.execution_offline:
                    self.execution_interrupted.set()
                    _ = await self.resume_ipc.wait()
                    raise CoreError("transport", "chaos: машина offline — исполнение невозможно")
                async with self._wave_lock:
                    wave_call = {
                        "op": "wave",
                        "lease": None if args.get("standalone") else [self.device_name, args["leaseId"]],
                        "project_id": args.get("projectId"),
                        "task_id": args.get("taskId"),
                        "flow_id": args["flowId"],
                        "context_id": args["contextId"],
                        "permission_mode": self.permission_mode,
                        "calls": args["calls"],
                    }
                    reply = require_json_object(
                        await self.driver.call(
                            wave_call,
                            self._interact,
                        ),
                        "wave reply",
                    )
                    # Sync-back только при эскалации (approve→allow_all внутри волны):
                    # эхо отправленного режима — no-op семантически, а протухшее эхо
                    # pump-итерации, стартовавшей до смены режима, не должно затирать её.
                    if str(reply["permission_mode"]) != str(wave_call["permission_mode"]):
                        await self._sync_permission_mode(str(reply["permission_mode"]))
                return reply["results"]
            case "resolve_approval":
                self._decisions.pop(str(args["approvalId"])).set_result(str(args["decision"]))
                return None
            case "mcp_clients":
                return []
            case "manage_mcp" | "connect_mcp":
                raise RuntimeError("No external clients in isolated test harness")
            case "list_agents":
                return await self.driver.call({"op": "list_agents"})
            case "set_tray_labels":
                self.tray_labels = (str(args["open"]), str(args["quit"]))
                return None
            case "restart_app":
                self.restarted = True
                return None
            case _:
                raise CoreError("unknown", f"unknown IPC command {command}")

    async def dispatch_pending(self) -> int:
        """Один проход фонового цикла приложения: волны сессий браузера без исполнителя."""
        async with self._wave_lock:
            sent_mode = self.permission_mode
            reply = require_json_object(
                await self.driver.call(
                    {
                        "op": "dispatch_pending",
                        "device_name": self.device_name,
                        "permission_mode": sent_mode,
                    },
                    self._interact,
                ),
                "dispatch reply",
            )
            if str(reply["permission_mode"]) != sent_mode:
                await self._sync_permission_mode(str(reply["permission_mode"]))
        dispatched = reply["dispatched"]
        if not isinstance(dispatched, int):
            raise RuntimeError(f"dispatch_pending: dispatched must be int, got {dispatched!r}")
        return dispatched

    def start_dispatch_pump(self) -> None:
        """Фоновый цикл подхвата волн — аналог loop'а ядра в настоящем приложении.

        Без него волны, припаркованные сервером из чата, никогда не доезжают до
        исполнения: в harness нет ядерного таймера, pump эмулирует его. Ошибки
        (offline, нет логина) проглатываются — настоящее ядро тоже просто ждёт.
        """
        if self._pump_task is not None:
            return
        self._pump_task = asyncio.get_running_loop().create_task(self._pump_loop())

    async def stop_dispatch_pump(self) -> None:
        if self._pump_task is None:
            return
        _ = self._pump_task.cancel()
        try:
            _ = await self._pump_task
        except asyncio.CancelledError:
            pass
        self._pump_task = None

    async def _pump_loop(self) -> None:
        session_dead = False
        while True:
            if self._signed_in:
                try:
                    _ = await self.dispatch_pending()
                    session_dead = False
                except CoreError as error:
                    # Фиделити production-ядру (lifecycle.rs): протухшая сессия не чинится
                    # сама — окно получает desktop://session-expired один раз на переход.
                    if error.kind == "unauthorized" and not session_dead:
                        session_dead = True
                        _ = cast(object, await self.page.evaluate(
                            "([event, payload]) => window.__linnex_desktop_test.emit(event, payload)",
                            [SESSION_EXPIRED_EVENT, None],
                        ))
                except Exception:  # noqa: BLE001 — pump не должен умирать никогда
                    pass
            await asyncio.sleep(0.25)

    async def _sync_permission_mode(self, mode: str) -> None:
        if mode == self.permission_mode:
            return
        self.permission_mode = mode
        _ = cast(object, await self.page.evaluate(
            "([event, payload]) => window.__linnex_desktop_test.emit(event, payload)",
            [PERMISSION_MODE_EVENT, mode],
        ))

    async def _interact(self, message: JsonObject) -> JsonObject | None:
        if "approval" in message:
            request = require_json_object(message["approval"], "approval")
            decision: asyncio.Future[str] = asyncio.get_running_loop().create_future()
            self._decisions[str(request["approval_id"])] = decision
            self.approval_requests.append(request)
            _ = cast(object, await self.page.evaluate(
                "([event, payload]) => window.__linnex_desktop_test.emit(event, payload)",
                [APPROVAL_EVENT, request],
            ))

            async def write_when_decided() -> None:
                # Ответ уезжает кликом пользователя, не удерживая цикл чтения: expiry
                # дедлайна ядра приходит тем же потоком строк. Отмена (expiry) — решения
                # нет и не нужно: ядро уже отменило вызов само.
                try:
                    answer = await decision
                except asyncio.CancelledError:
                    return
                self.driver.write_interaction({"decision": answer})

            _ = asyncio.get_running_loop().create_task(write_when_decided())
            return None
        if "approval_expired" in message:
            # Фиделити окну: дедлайн карточки в ядре → desktop://approval-expired,
            # shell снимает карточку; pending-решение мертво — вызов уже отменён.
            expired = require_json_object(message["approval_expired"], "approval_expired")
            tool_call_id = str(expired["approval_id"])
            pending = self._decisions.pop(tool_call_id, None)
            if pending is not None and not pending.done():
                _ = pending.cancel()
            _ = cast(object, await self.page.evaluate(
                "([event, payload]) => window.__linnex_desktop_test.emit(event, payload)",
                [APPROVAL_EXPIRED_EVENT, tool_call_id],
            ))
            return None
        if "open_url" in message:
            await self._approve_login(str(message["open_url"]))
            return None
        raise RuntimeError(f"unexpected core driver line: {message}")


async def open_companion(page: Page, bridge: DesktopBridge) -> Locator:
    """Окно с мостом к ядру; возвращает `companion-shell`."""
    _ = cast(object, await page.expose_function("__linnex_ipc", bridge.handle))  # pyright: ignore[reportUnknownMemberType]
    _ = cast(object, await page.add_init_script(MOCK_TAURI_JS))
    _ = await page.goto(
        f"{bridge.host}/static/frontend/companion.html", wait_until="domcontentloaded"
    )
    shell = page.locator("companion-shell")
    await expect(shell).to_be_attached(timeout=20_000)
    return shell


WORKSPACE_SKILL: MockLLMQueuedResponse = {
    "type": "tool_call",
    "tool": "load_agent_skill",
    "args": {"agent_skill_id": "desktop-workspace"},
}


async def queue_responses(responses: list[MockLLMQueuedResponse]) -> None:
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(redis_client, responses, test_scope=ui_e2e_test_scope())
    finally:
        await redis_client.close()


async def open_workspace_chat_window(bridge: DesktopBridge) -> Locator:
    """Выбор папки в окне обновляет привязку и ревизию для хода A2A."""
    shell = await open_companion(bridge.page, bridge)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    await shell.get_by_role("button", name="Выбрать папку").click()
    await expect(shell.locator("flow-ui-workspace .folder")).to_have_text(bridge.workspace.name, timeout=10_000)
    return shell


async def open_signed_in_chat(bridge: DesktopBridge):
    """Вход через браузерный approval и открытый чат дефолтного агента.

    Возвращает (shell, chat, composer): shell нужен assertions вне чата
    (экран входа, баннеры), chat/composer — ходу переписки.
    """
    shell = await open_workspace_chat_window(bridge)
    chat = shell.locator("platform-flow-ui").first
    await expect(chat).to_be_visible(timeout=45_000)
    composer = chat.locator('textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)
    return shell, chat, composer


def browser_login_approver(page: Page) -> Callable[[str], Awaitable[None]]:
    """Пользователь в браузере: открывает ссылку входа устройства и подтверждает её."""

    async def approve(url: str) -> None:
        auth_page = await page.context.new_page()
        try:
            _ = await auth_page.goto(url, wait_until="domcontentloaded")
            await auth_page.locator("desktop-auth-page platform-button button").click()
            await auth_page.wait_for_url("http://127.0.0.1:*/**", timeout=30_000)
        finally:
            await auth_page.close()

    return approve


def make_mock_workspace() -> Path:
    """Реальная temp-папка «рабочего стола» пользователя с типичными файлами."""
    root = Path(tempfile.mkdtemp(prefix="linnex-desktop-test-"))
    (root / "documents").mkdir()
    _ = (root / "documents" / "отчёт.txt").write_text(
        "Продажи за квартал выросли на 12%.\n", encoding="utf-8"
    )
    _ = (root / "documents" / "notes.md").write_text(
        "# Заметки\n\n- позвонить поставщику\n", encoding="utf-8"
    )
    _ = (root / "data.csv").write_text("sku;qty\nA-1;10\n", encoding="utf-8")
    return root


def cleanup_mock_workspace(root: Path) -> None:
    # Тест вправе удалить папку из-под ядра (corner «папка удалена») — cleanup идемпотентен.
    shutil.rmtree(root, ignore_errors=True)


async def close_pending_test_waves(*, company_id: str, user_id: str) -> None:
    """До запуска Desktop закрыть оставшиеся волны только тестового пользователя воркера."""
    waves = await ClientToolWave.list_pending_for_user_by_parked_at_asc(
        company_id=company_id, user_id=user_id,
    )
    for wave in waves:
        _ = await ClientToolWave.close(task_id=wave.task_id, reason=ClientToolWaveCloseReason.canceled)


async def open_agent_picker(shell: Locator) -> None:
    """После входа окно открывает чат последнего агента (по умолчанию Lara); выбор — кнопкой «Агенты»."""
    agents_button = shell.locator(".bar .chip").first
    await expect(agents_button).to_be_visible(timeout=30_000)
    await agents_button.click()
    await expect(shell.locator(".agent").first).to_be_visible(timeout=15_000)
