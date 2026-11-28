/**
 * Типизированный мост WebView ↔ Tauri Rust IPC для Linnex Desktop.
 *
 * В браузере ``isTauriDesktop()`` — false и мост инертен; в Tauri окне команды
 * уходят в Rust через ``window.__TAURI__.core.invoke`` без npm-зависимостей в веб-сборке.
 */

export interface DesktopAuthProfile {
    host: string;
    company_id: string;
    company_name: string;
    company_subdomain: string;
    user_id: string;
    user_name: string;
}

export interface DesktopWorkspaceInfo {
    path: string;
    os_platform: string;
    default_shell: string;
    git_branch: string | null;
    has_agents_md: boolean;
}

export interface DesktopLocalToolCall {
    tool_call_id: string;
    name: string;
    arguments: Record<string, unknown>;
}

export interface DesktopLocalToolResult {
    tool_call_id: string;
    content: string;
    is_error?: boolean;
    files?: { file_id?: string | null; url?: string; original_name?: string; content_type?: string }[];
}

export interface DesktopApprovalRequest {
    tool_call_id: string;
    name: string;
    arguments: Record<string, unknown>;
    diff?: string | null;
    command?: string | null;
}

export type DesktopApprovalDecision = 'approve' | 'approve_always' | 'reject';

interface TauriInvokeApi {
    core?: { invoke?: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T> };
    event?: { listen?: (event: string, handler: (e: { payload: unknown }) => void) => Promise<() => void> };
}

function tauriApi(): TauriInvokeApi | null {
    if (typeof window === 'undefined') return null;
    const candidate = (window as unknown as { __TAURI__?: TauriInvokeApi }).__TAURI__;
    if (!candidate || typeof candidate !== 'object' || !candidate.core || typeof candidate.core.invoke !== 'function') {
        return null;
    }
    return candidate;
}

export function isTauriDesktop(): boolean {
    return tauriApi() !== null;
}

async function invoke<T>(cmd: string, args: Record<string, unknown> = {}): Promise<T> {
    const api = tauriApi();
    if (api === null || !api.core || typeof api.core.invoke !== 'function') {
        throw new Error(`tauri-desktop-bridge: not running inside Tauri (cmd ${cmd})`);
    }
    return api.core.invoke<T>(cmd, args);
}

// --- Подключение и ключи (OS keychain) ---

export async function desktopGetAuthProfile(): Promise<DesktopAuthProfile | null> {
    return invoke<DesktopAuthProfile | null>('get_auth_profile');
}

export async function desktopSaveAuthProfile(profile: DesktopAuthProfile & { api_key: string }): Promise<void> {
    return invoke<void>('save_auth_profile', { profile });
}

export async function desktopClearAuthProfile(): Promise<void> {
    return invoke<void>('clear_auth_profile');
}

export async function desktopGetApiKey(): Promise<string | null> {
    return invoke<string | null>('get_api_key');
}

export async function desktopExchangeAuthCode(handoffCode: string): Promise<DesktopAuthProfile & { api_key: string }> {
    return invoke<DesktopAuthProfile & { api_key: string }>('exchange_auth_code', { handoffCode });
}

/** PKCE-параметры новой попытки входа: state/verifier живут в Rust до callback. */
export async function desktopBeginLogin(approveUrl: string): Promise<void> {
    return invoke<void>('begin_login', { approveUrl });
}

// --- Окно и трей ---

export async function desktopSetWindowMode(mode: 'compact' | 'expanded'): Promise<void> {
    return invoke<void>('set_window_mode', { mode });
}

export async function desktopHideToTray(): Promise<void> {
    return invoke<void>('hide_to_tray');
}

export async function desktopOpenPlatform(path: string): Promise<void> {
    return invoke<void>('open_platform', { path });
}

// --- Рабочая папка ---

export async function desktopPickWorkspaceFolder(): Promise<DesktopWorkspaceInfo | null> {
    return invoke<DesktopWorkspaceInfo | null>('pick_workspace_folder');
}

export async function desktopGetWorkspace(): Promise<DesktopWorkspaceInfo | null> {
    return invoke<DesktopWorkspaceInfo | null>('get_workspace');
}

/** Режимы подтверждений: ask — спрашивать всё пишущее; auto_edit — правки файлов без карточки, shell/delete спрашивает; allow_all — «разрешить всегда», ничего не спрашивает до конца сессии приложения. */
export type DesktopPermissionMode = 'ask' | 'auto_edit' | 'allow_all';

export async function desktopSetPermissionMode(mode: DesktopPermissionMode): Promise<void> {
    return invoke<void>('set_permission_mode', { mode });
}

export async function desktopGetPermissionMode(): Promise<DesktopPermissionMode> {
    return invoke<DesktopPermissionMode>('get_permission_mode');
}

// --- Локальные инструменты ---

/** Батч исполнения: Rust исполняет read-only вызовы сразу, пишущие — после approve-эвентов UI. */
/** Контекст активной сессии для upload/download: ключ, база files API и выбранный агент. */
export interface DesktopActiveSession {
    api_key: string;
    files_api_base: string;
    flow_id: string;
    session_id: string;
}

export async function desktopSetActiveSession(session: DesktopActiveSession | null): Promise<void> {
    return invoke<void>('set_active_session', { session });
}

export async function desktopExecuteLocalTools(calls: DesktopLocalToolCall[]): Promise<DesktopLocalToolResult[]> {
    return invoke<DesktopLocalToolResult[]>('execute_local_tools', { calls });
}

export async function desktopResolveApproval(toolCallId: string, decision: DesktopApprovalDecision): Promise<void> {
    return invoke<void>('resolve_approval', { toolCallId, decision });
}

/** Подписка UI на запросы подтверждения от Rust (diff/команда). */
export async function desktopListenApprovals(handler: (request: DesktopApprovalRequest) => void): Promise<() => void> {
    const api = tauriApi();
    if (api === null || !api.event || typeof api.event.listen !== 'function') {
        throw new Error('tauri-desktop-bridge: event API unavailable');
    }
    return api.event.listen('desktop://approval-request', (e) => handler(e.payload as DesktopApprovalRequest));
}

/** Подписка UI на системные события трея/окна (фоновая работа агента, deep-link). */
export async function desktopListenEvents(handler: (payload: unknown) => void): Promise<() => void> {
    const api = tauriApi();
    if (api === null || !api.event || typeof api.event.listen !== 'function') {
        throw new Error('tauri-desktop-bridge: event API unavailable');
    }
    return api.event.listen('desktop://event', (e) => handler(e.payload));
}
