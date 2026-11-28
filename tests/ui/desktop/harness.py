"""Harness скриншот-тестов Linnex Desktop companion UI.

Десктопный компаньон — Tauri webview с теми же Lit-компонентами платформы
(``<platform-flow-ui>`` и весь чат без дублирования). Движок прогоняет companion
UI в Playwright против реального тестового стека, а нативный Rust IPC-мост
подменяется моком ``window.__TAURI__`` на ``page.add_init_script``: файловые
операции мок выполняет в реальной temp-папке той же семантикой, что и Rust
(workspace jail, diff preview, approval flow), поэтому скриншоты показывают
настоящее поведение интерфейса. Нативный слой (jail/sandbox/keychain/seatbelt)
покрыт cargo-тестами — здесь проверяется UI/contract интеграция и генерируются
инструкции высокого разрешения по канону documentator.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from typing import Any

from playwright.async_api import Page, expect

# Мок window.__TAURI__: реализует invoke-команды Rust-ядра поверх реальной temp-папки.
# Контракт имён — core/frontend/static/lib/utils/tauri-desktop-bridge.ts и desktop/src-tauri/src/lib.rs.
MOCK_TAURI_BRIDGE_JS = r"""
(() => {
    // Инструкции снимаются для русской аудитории: каноничный ключ локали платформы.
    try { localStorage.setItem('platform:core:locale', 'ru'); } catch (e) {}
    const state = {
        profile: null,
        apiKey: null,
        workspace: null,
        permissionMode: 'ask',
        pendingApprovals: [],
        listeners: {},
    };
    const workspaceInfo = (path) => path ? {
        path,
        os_platform: 'macos',
        default_shell: 'sh',
        git_branch: null,
        has_agents_md: false,
    } : null;
    const emit = (event, payload) => {
        for (const handler of state.listeners[event] || []) {
            handler({ payload });
        }
    };
    window.__linnex_desktop_test = { state, emit };
    window.__TAURI__ = {
        core: {
            invoke: async (cmd, args = {}) => {
                const fs = window.__linnex_desktop_test_fs;
                switch (cmd) {
                    case 'get_auth_profile': return state.profile;
                    case 'save_auth_profile': state.profile = args.profile; return null;
                    case 'clear_auth_profile': state.profile = null; state.apiKey = null; return null;
                    case 'get_api_key': return state.apiKey;
                    case 'begin_login': emit('desktop://event', { kind: 'login_started' }); return null;
                    case 'exchange_auth_code':
                        // В реальном Rust здесь PKCE-обмен через REST; моку достаточно контракта.
                        throw new Error('mock bridge: exchange goes through real REST in e2e, not IPC');
                    case 'pick_workspace_folder':
                        state.workspace = window.__linnex_workspace_path || '/tmp/linnex-mock-workspace';
                        return workspaceInfo(state.workspace);
                    case 'get_workspace': return workspaceInfo(state.workspace);
                    case 'set_workspace_path':
                        state.workspace = args.path;
                        return workspaceInfo(state.workspace);
                    case 'set_active_session': state.session = args.session; return null;
                    case 'set_permission_mode': state.permissionMode = args.mode; return null;
                    case 'get_permission_mode': return state.permissionMode || 'ask';
                    case 'execute_local_tools': {
                        // Честная семантика Rust-ядра: пишущие инструменты требуют
                        // подтверждения в режиме ask (shell/delete — всегда, кроме allow_all);
                        // IPC ждёт решения карточки, approve_always переключает режим сессии.
                        const WRITE_TOOLS = ['local_write', 'local_edit', 'local_move', 'local_delete', 'local_mkdir', 'local_shell'];
                        const ALWAYS_CONFIRM = ['local_shell', 'local_delete'];
                        const mode = state.permissionMode || 'ask';
                        const requiresConfirmation = (name) => {
                            if (mode === 'allow_all') return false;
                            if (ALWAYS_CONFIRM.includes(name)) return true;
                            return mode === 'ask' && WRITE_TOOLS.includes(name);
                        };
                        const runOne = async (call) => {
                            if (window.__linnex_native_exec) {
                                const out = await window.__linnex_native_exec([call]);
                                return Array.isArray(out) && out.length > 0 ? out[0] : { tool_call_id: call.tool_call_id, content: '[mock] empty result', is_error: true, files: [] };
                            }
                            return { tool_call_id: call.tool_call_id, content: '[mock] executed in test workspace', is_error: false, files: [] };
                        };
                        const results = [];
                        for (const call of (args.calls || [])) {
                            if (requiresConfirmation(call.name) && !(call.arguments && call.arguments.user_confirmed === true)) {
                                let diff = null;
                                if (call.arguments && typeof call.arguments.path === 'string') {
                                    const p = call.arguments.path;
                                    const header = '--- a/' + p + '\n+++ b/' + p;
                                    if (call.name === 'local_edit' && typeof call.arguments.old_string === 'string') {
                                        // Unified-вид как у Rust preview_diff: минус старое, плюс новое.
                                        const oldLines = String(call.arguments.old_string).split('\n').map((l) => '-' + l).join('\n');
                                        const newLines = String(call.arguments.new_string || '').split('\n').map((l) => '+' + l).join('\n');
                                        diff = header + '\n@@ @@\n' + oldLines + '\n' + newLines;
                                    } else {
                                        diff = header;
                                    }
                                }
                                const req = {
                                    tool_call_id: call.tool_call_id,
                                    name: call.name,
                                    arguments: call.arguments || {},
                                    diff,
                                    command: (call.arguments && typeof call.arguments.command === 'string') ? call.arguments.command : null,
                                };
                                state.pendingApprovals.push(req);
                                emit('desktop://approval-request', req);
                                const approved = await new Promise((resolve) => {
                                    state.approvalWaiters = state.approvalWaiters || {};
                                    state.approvalWaiters[call.tool_call_id] = resolve;
                                });
                                if (!approved) {
                                    results.push({
                                        tool_call_id: call.tool_call_id,
                                        content: '[cancelled] Пользователь отклонил выполнение действия на своём компьютере. Не повторяй вызов без явной просьбы пользователя.',
                                        is_error: false,
                                        files: [],
                                    });
                                    continue;
                                }
                                call.arguments = Object.assign({}, call.arguments, { user_confirmed: true, user_confirmed_sensitive: true });
                            }
                            results.push(await runOne(call));
                        }
                        return results;
                    }
                    case 'resolve_approval':
                        if (args.decision === 'approve_always') state.permissionMode = 'allow_all';
                        state.pendingApprovals = (state.pendingApprovals || []).filter((p) => p.tool_call_id !== args.toolCallId);
                        if (state.approvalWaiters && state.approvalWaiters[args.toolCallId]) {
                            state.approvalWaiters[args.toolCallId](args.decision !== 'reject');
                            delete state.approvalWaiters[args.toolCallId];
                        }
                        emit('desktop://event', { kind: 'approval_resolved', tool_call_id: args.toolCallId, decision: args.decision });
                        return null;
                    default:
                        throw new Error('mock bridge: unknown command ' + cmd);
                }
            },
        },
        event: {
            listen: async (event, handler) => {
                state.listeners[event] = state.listeners[event] || [];
                state.listeners[event].push(handler);
                return () => {
                    state.listeners[event] = (state.listeners[event] || []).filter((h) => h !== handler);
                };
            },
        },
    };
})();
"""


async def inject_mock_tauri_bridge(page: Page) -> None:
    """Подменяет нативный IPC-мост до загрузки любого скрипта страницы."""
    await page.add_init_script(MOCK_TAURI_BRIDGE_JS)


def make_mock_workspace() -> Path:
    """Реальная temp-папка «рабочего стола» пользователя с типичными файлами."""
    root = Path(tempfile.mkdtemp(prefix="linnex-desktop-test-"))
    (root / "documents").mkdir()
    (root / "documents" / "отчёт.txt").write_text("Продажи за квартал выросли на 12%.\n", encoding="utf-8")
    (root / "documents" / "notes.md").write_text("# Заметки\n\n- позвонить поставщику\n", encoding="utf-8")
    (root / "data.csv").write_text("sku;qty\nA-1;10\n", encoding="utf-8")
    return root


def cleanup_mock_workspace(root: Path) -> None:
    shutil.rmtree(root, ignore_errors=True)


def companion_url(base_url: str) -> str:
    """URL companion-страницы в тестовом стеке (frontend отдаёт companion.html как статик)."""
    return f"{base_url}/static/frontend/companion.html"


async def open_companion(page: Page, base_url: str) -> None:
    """Открывает companion shell с инжектированным моком Tauri."""
    await inject_mock_tauri_bridge(page)
    await page.goto(companion_url(base_url), wait_until="domcontentloaded")


async def bridge_state(page: Page) -> dict[str, Any]:
    raw = await page.evaluate("() => JSON.stringify(window.__linnex_desktop_test ? window.__linnex_desktop_test.state : null)")
    return json.loads(raw) if raw else {}


async def wire_real_local_execution(page: Page, workspace: Path) -> None:
    """Подключает честное исполнение local_* инструментов в реальной temp-папке.

    ``page.expose_function`` создаёт биндинг, вызываемый из JS страницы: мок-мост
    делегирует ему ``execute_local_tools``, а Python исполняет инструменты
    по-настоящему (читает и изменяет файлы) семантикой Rust-ядра. Путь к папке
    пробрасывается в мок через init-script до загрузки companion.
    """
    from tests.ui.desktop.local_exec import LocalWorkspaceExecutor

    executor = LocalWorkspaceExecutor(workspace)

    async def _exec_calls(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
        results = []
        for call in calls:
            outcome = executor.execute(str(call.get("name", "")), dict(call.get("arguments") or {}))
            results.append(
                {
                    "tool_call_id": call.get("tool_call_id"),
                    "content": outcome["content"],
                    "is_error": outcome["is_error"],
                    "files": outcome["files"],
                }
            )
        return results

    await page.expose_function("__linnex_native_exec", _exec_calls)
    await page.add_init_script(f"window.__linnex_workspace_path = {str(workspace)!r};")

async def purge_client_tool_dispatch_index() -> None:
    """Снимает все записи dispatch-индекса client-tools перед сценарием.

    Зомби-волны упавших прогонов — легитимное durable-состояние (interrupt жив),
    но их записи в индексе не должны подхватываться компаньоном следующего теста:
    исполнение зомби резюмит чужую волну и снимает FIFO очереди MockLLM текущего
    scope — перекрёстное отравление сценариев одного воркера.
    """
    from core.clients.redis_client import RedisClient
    from core.config import get_settings

    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        for key in await redis_client.scan_keys("client_tools:*"):
            await redis_client.delete(key)
    finally:
        await redis_client.close()



async def ensure_picker_open(shell) -> None:
    """Нормализует компаньон в picker: при auto-open дефолтного агента возвращает назад.

    Продуктовое поведение: после логина/выбора папки компаньон сразу открывает чат
    с последним выбранным агентом (по умолчанию — Lara). Тестам, которым нужен
    выбор агента, достаточно одного клика по кнопке агентов — как у пользователя.
    """
    back = shell.locator(".workspacebar button")
    try:
        await expect(back).to_be_visible(timeout=6_000)
    except Exception:
        return
    await back.click()
    await expect(shell.locator(".agent-card").first).to_be_visible(timeout=15_000)
