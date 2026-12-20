/**
 * Мост окна Linnex Agent к Rust IPC (`desktop/src-tauri/src/commands.rs`).
 *
 * Команды и события совпадают с `tauri::generate_handler!` и событиями `desktop://*`; паритет
 * сверяет гейт `scripts/gates/desktop/ipc_contract.py`. Типы приходят из Rust (ts-rs, `desktop-ipc/`)
 * и из клиентского контракта (`a2a/contract.gen.ts`). Вне окна Tauri мост бросает ошибку.
 */

import type { ClientToolCallSpec, ClientToolResultItem } from '../a2a/contract.gen.js';
import type { ApprovalDecision } from './desktop-ipc/ApprovalDecision.js';
import type { ApprovalRequest } from './desktop-ipc/ApprovalRequest.js';
import type { Credentials } from './desktop-ipc/Credentials.js';
import type { FlowSummary } from './desktop-ipc/FlowSummary.js';
import type { McpNext } from './desktop-ipc/McpNext.js';
import type { McpClient } from './desktop-ipc/McpClient.js';
import type { PermissionMode } from './desktop-ipc/PermissionMode.js';
import type { RepositoryAction } from './desktop-ipc/RepositoryAction.js';
import type { RepositoryReview } from './desktop-ipc/RepositoryReview.js';
import type { WorkspaceInfo } from './desktop-ipc/WorkspaceInfo.js';

export type { ApprovalDecision, ApprovalRequest, Credentials, FlowSummary, McpClient, McpNext, PermissionMode, WorkspaceInfo, RepositoryAction, RepositoryReview };

/** `app.withGlobalTauri` манифеста Tauri: API окна без npm-пакетов в бандле. */
interface TauriGlobal {
    core: { invoke<T>(command: string, args?: Record<string, unknown>): Promise<T> };
    event: { listen<T>(event: string, handler: (event: { payload: T }) => void): Promise<() => void> };
}

declare global {
    interface Window {
        __TAURI__?: TauriGlobal;
    }
}

function tauri(): TauriGlobal {
    const api = window.__TAURI__;
    if (api === undefined) {
        throw new Error('tauri-desktop-bridge: window.__TAURI__ is missing — page is not running in Linnex Agent');
    }
    return api;
}

export function isLinnexAgentWindow(): boolean {
    return window.__TAURI__ !== undefined;
}

/**
 * Машинная классификация отказа IPC: типизированный конверт Rust (`{kind, message}`)
 * приходит rejection'ом invoke как есть — и в production, и в e2e-моке.
 * `unauthorized` — сессия протухла/отозвана: окно обязано уйти в повторный вход.
 */
export function desktopErrorKind(error: unknown): string | null {
    if (error !== null && typeof error === 'object' && 'kind' in error) {
        const kind = (error as { kind: unknown }).kind;
        if (typeof kind === 'string') return kind;
    }
    return null;
}

/** Текст ошибки IPC для показа: конверт несёт message, прочее — стандартная выжимка. */
export function desktopErrorText(error: unknown): string {
    if (error !== null && typeof error === 'object' && 'message' in error) {
        const message = (error as { message: unknown }).message;
        if (typeof message === 'string') return message;
    }
    return error instanceof Error ? error.message : String(error);
}

function invoke<T>(command: string, args: Record<string, unknown> = {}): Promise<T> {
    return tauri().core.invoke<T>(command, args);
}

function listen<T>(event: string, handler: (payload: T) => void): Promise<() => void> {
    return tauri().event.listen<T>(event, (received) => handler(received.payload));
}

export const desktopIpc = {
    getSession: () => invoke<Credentials | null>('get_session'),
    login: () => invoke<Credentials>('login'),
    logout: () => invoke<void>('logout'),
    getDeviceName: () => invoke<string>('get_device_name'),
    repository: (projectId: string | null, revision: string, action: RepositoryAction) =>
        invoke<RepositoryReview>('workspace_repository', { projectId, revision, action }),
    getWorkspace: (projectId: string | null) => invoke<WorkspaceInfo | null>('get_workspace', { projectId }),
    revokeWorkspace: (projectId: string | null, revision: string) => invoke<void>('revoke_workspace', { projectId, revision }),
    pickWorkspaceFolder: (projectId: string | null) => invoke<WorkspaceInfo | null>('pick_workspace_folder', { projectId }),
    getPermissionMode: (projectId: string | null) => invoke<PermissionMode>('get_permission_mode', { projectId }),
    setPermissionMode: (mode: PermissionMode, projectId: string | null) => invoke<void>('set_permission_mode', { mode, projectId }),
    executeLocalTools: (flowId: string, contextId: string, calls: ClientToolCallSpec[], projectId: string | null, taskId: string, leaseId: string) =>
        invoke<ClientToolResultItem[]>('execute_local_tools', { flowId, contextId, calls, projectId, taskId, leaseId }),
    cancelLocalTools: (leaseId: string) => invoke<void>('cancel_local_tools', { leaseId }),
    resolveApproval: (approvalId: string, decision: ApprovalDecision) =>
        invoke<void>('resolve_approval', { approvalId, decision }),
    manageMcp: () => invoke<void>('manage_mcp'),
    mcpClients: () => invoke<McpClient[]>('mcp_clients'),
    connectMcp: (client: McpClient) => invoke<McpNext>('connect_mcp', { client }),
    listAgents: () => invoke<FlowSummary[]>('list_agents'),
    setTrayLabels: (open: string, quit: string) => invoke<void>('set_tray_labels', { open, quit }),
    restartApp: () => invoke<void>('restart_app'),
};

export const desktopEvents = {
    onApprovalRequest: (handler: (request: ApprovalRequest) => void) =>
        listen<ApprovalRequest>('desktop://approval-request', handler),
    /** Карточка без ответа истекла: вызов отменён, карточку надо убрать. */
    onApprovalExpired: (handler: (approvalId: string) => void) =>
        listen<string>('desktop://approval-expired', handler),
    onPermissionMode: (handler: (mode: PermissionMode) => void) =>
        listen<PermissionMode>('desktop://permission-mode', handler),
    /** Новая версия скачана и установлена: применится после перезапуска. */
    onUpdateInstalled: (handler: (version: string) => void) =>
        listen<string>('desktop://update-installed', handler),
    /**
     * Фоновый подхват волн получил 401: сессия мертва, нужен повторный вход.
     * Проактивный канал — пользователь мог ничего не нажимать.
     */
    onSessionExpired: (handler: () => void) =>
        listen<null>('desktop://session-expired', () => handler()),
};
