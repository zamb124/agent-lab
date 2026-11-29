/**
 * Корневой элемент Linnex Desktop: login → workspace → agent picker → чат.
 *
 * Внутри Tauri монтируется штатный <platform-flow-ui> с космической темой;
 * локальные инструменты исполняются через tauri-desktop-bridge → Rust IPC.
 */

import { css, html, nothing, type TemplateResult } from 'lit';
import type { PropertyDeclarations } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { resolveInitialUiLocale } from '@platform/lib/utils/i18n-initial-locale.js';
import { LINNEX_PROD_HOST } from '@platform/lib/utils/linnex-prod-host.js';
import { storageGet, storageSet } from '@platform/lib/utils/platform-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import '@platform/lib/flow-ui/components/platform-flow-ui.js';
import { buildClientToolResultsMessage, buildSendMessageBody } from '@platform/lib/a2a/a2a-codec.js';
import { consumeA2AStream } from '@platform/lib/a2a/a2a-stream.js';
import {
    desktopExecuteLocalTools,
    type DesktopWorkspaceInfo,
    desktopSetActiveSession,
    desktopResolveApproval,
    desktopGetApiKey,
    desktopGetAuthProfile,
    desktopListenApprovals,
    desktopListenEvents,
    desktopPickWorkspaceFolder,
    desktopGetWorkspace,
    desktopSetPermissionMode,
    desktopGetPermissionMode,
    type DesktopPermissionMode,
    desktopBeginLogin,
    desktopExchangeAuthCode,
    desktopSetWindowMode,
    isTauriDesktop,
    type DesktopLocalToolCall,
} from '@platform/lib/utils/tauri-desktop-bridge.js';
import type { ClientToolsInterruptWire, ClientToolExecutionOutcome } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';

const COMPANION_AGENT_STORAGE_KEY = platformStorageKey('frontend', 'companion.agent');
const COMPANION_DEVICE_STORAGE_KEY = platformStorageKey('frontend', 'companion.device_id');

type ShellPhase = 'loading' | 'login' | 'connecting' | 'workspace' | 'picker' | 'chat';

interface AgentCard {
    flow_id: string;
    name: string;
    description: string;
    store_card_image_url: string | null;
    hidden?: boolean;
}

export class CompanionShell extends PlatformElement {
    static override properties: PropertyDeclarations = {
        _phase: { state: true },
        _host: { state: true },
        _apiKey: { state: true },
        _userName: { state: true },
        _companyName: { state: true },
        _agents: { state: true },
        _activeFlowId: { state: true },
        _workspacePath: { state: true },
        _expanded: { state: true },
        _handoffCode: { state: true },
        _loginError: { state: true },
        _loginBusy: { state: true },
        _agentFilter: { state: true },
        _i18n: { state: true },
    };

    declare private _phase: ShellPhase;
    declare private _host: string;
    declare private _apiKey: string | null;
    declare private _userName: string;
    declare private _companyName: string;
    declare private _agents: AgentCard[];
    declare private _activeFlowId: string;
    declare private _workspacePath: string;
    private _workspaceInfo: DesktopWorkspaceInfo | null = null;
    declare private _expanded: boolean;
    declare private _handoffCode: string;
    declare private _loginError: string;
    declare private _loginBusy: boolean;
    declare private _agentFilter: string;
    declare private _i18n: Record<string, string>;

    constructor() {
        super();
        this._phase = 'loading';
        this._host = '';
        this._apiKey = null;
        this._userName = '';
        this._companyName = '';
        this._agents = [];
        this._activeFlowId = '';
        this._workspacePath = '';
        this._expanded = false;
        this._handoffCode = '';
        this._loginError = '';
        this._loginBusy = false;
        this._agentFilter = '';
        this._i18n = {};
    }

    private _dispatchTimer: number | null = null;
    private _dispatchBusy = false;
    private _activeDispatches: Map<string, string> = new Map();
    private _deviceName = '';
    private _unlistenApproval: (() => void) | null = null;
    private _unlistenEvents: (() => void) | null = null;
    private _pendingApprovals: Map<string, { name: string; arguments: Record<string, unknown>; diff?: string | null }> = new Map();
    private _permissionMode: DesktopPermissionMode = 'ask';

    static override styles = css`
        :host {
            display: block;
            height: 100%;
            font-family: 'Inter', system-ui, sans-serif;
            color: #e8ecf4;
        }
        .shell {
            height: 100%;
            display: flex;
            flex-direction: column;
            border-radius: 16px;
            overflow: hidden;
            background: linear-gradient(160deg, rgba(13, 17, 28, 0.97), rgba(9, 12, 22, 0.98));
            border: 1px solid rgba(120, 150, 255, 0.14);
            box-shadow: 0 24px 64px rgba(0, 0, 0, 0.55);
            backdrop-filter: blur(18px);
        }
        .dragbar {
            -webkit-app-region: drag;
            height: 34px;
            display: flex;
            align-items: center;
            padding: 0 10px;
            gap: 8px;
            flex: 0 0 auto;
            border-bottom: 1px solid rgba(120, 150, 255, 0.08);
        }
        .dragbar .dot { width: 8px; height: 8px; border-radius: 50%; background: rgba(120, 150, 255, 0.5); }
        .dragbar .title { font-size: 12px; letter-spacing: 0.08em; text-transform: uppercase; color: rgba(232, 236, 244, 0.55); flex: 1; }
        .dragbar button {
            -webkit-app-region: no-drag;
            background: none; border: none; color: rgba(232, 236, 244, 0.6);
            cursor: pointer; font-size: 14px; padding: 2px 6px; border-radius: 6px;
        }
        .dragbar button:hover { background: rgba(120, 150, 255, 0.12); color: #fff; }
        .body { flex: 1; min-height: 0; display: flex; flex-direction: column; }
        .center {
            flex: 1; display: flex; flex-direction: column; align-items: center;
            justify-content: center; gap: 18px; padding: 28px; text-align: center;
        }
        .logo {
            width: 72px; height: 72px; border-radius: 20px;
            background: conic-gradient(from 210deg, #38bdf8, #818cf8, #c084fc, #38bdf8);
            display: flex; align-items: center; justify-content: center;
            font-size: 34px; box-shadow: 0 0 42px rgba(129, 140, 248, 0.45);
        }
        h1 { font-size: 22px; margin: 0; font-weight: 600; letter-spacing: -0.01em; }
        .sub { color: rgba(232, 236, 244, 0.6); font-size: 13px; line-height: 1.5; max-width: 320px; margin: 0; }
        .cta {
            background: linear-gradient(120deg, #38bdf8, #818cf8);
            color: #0b0f1c; border: none; padding: 12px 26px; border-radius: 12px;
            font-size: 14px; font-weight: 600; cursor: pointer;
            box-shadow: 0 6px 24px rgba(56, 189, 248, 0.35);
        }
        .cta:hover { filter: brightness(1.08); }
        .cta:disabled { opacity: 0.5; cursor: default; }
        .ghost {
            background: none; border: 1px solid rgba(120, 150, 255, 0.25); color: rgba(232, 236, 244, 0.75);
            padding: 10px 18px; border-radius: 12px; font-size: 13px; cursor: pointer;
        }
        .error { color: #fca5a5; font-size: 12px; }
        .cards { display: flex; flex-direction: column; gap: 10px; width: 100%; padding: 6px 14px 14px; overflow-y: auto; box-sizing: border-box; }
        .pickerhead { padding: 14px 14px 8px; display: flex; flex-direction: column; gap: 10px; }
        .pickertitle { font-size: 15px; font-weight: 600; letter-spacing: -0.01em; }
        .pickersearch {
            background: rgba(255, 255, 255, 0.05); border: 1px solid rgba(120, 150, 255, 0.18);
            border-radius: 10px; padding: 9px 12px; color: inherit; font: inherit; font-size: 13px;
            outline: none; width: 100%; box-sizing: border-box;
        }
        .pickersearch:focus { border-color: rgba(56, 189, 248, 0.55); }
        .pickersearch::placeholder { color: rgba(232, 236, 244, 0.4); }
        .emptyagents { padding: 26px 8px; text-align: center; font-size: 12px; color: rgba(232, 236, 244, 0.55); line-height: 1.55; }
        .agent-card {
            display: flex; align-items: center; gap: 12px; padding: 12px 14px; border-radius: 14px;
            background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(120, 150, 255, 0.12);
            cursor: pointer; text-align: left; width: 100%; color: inherit; font: inherit;
        }
        .agent-card:hover { background: rgba(120, 150, 255, 0.1); border-color: rgba(120, 150, 255, 0.35); }
        .agent-card .avatar {
            width: 40px; height: 40px; border-radius: 12px; flex: 0 0 auto;
            background: linear-gradient(140deg, rgba(56, 189, 248, 0.35), rgba(129, 140, 248, 0.35));
            display: flex; align-items: center; justify-content: center; font-size: 19px;
        }
        .agent-card .meta { min-width: 0; }
        .agent-card .name { font-size: 14px; font-weight: 600; }
        .agent-card .desc { font-size: 12px; color: rgba(232, 236, 244, 0.55); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .workspacebar {
            display: flex; align-items: center; gap: 8px; padding: 8px 12px;
            border-bottom: 1px solid rgba(120, 150, 255, 0.08); font-size: 12px;
            color: rgba(232, 236, 244, 0.6); flex: 0 0 auto;
        }
        .workspacebar .path { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; direction: rtl; text-align: left; }
        .dispatchbar {
            display: flex; align-items: center; gap: 6px;
            padding: 4px 12px; font-size: 11px;
            color: var(--color-accent, #8f7cff);
            background: color-mix(in srgb, var(--color-accent, #8f7cff) 10%, transparent);
            border-bottom: 1px solid color-mix(in srgb, var(--color-accent, #8f7cff) 25%, transparent);
        }
        .dispatchbar .pulse {
            width: 6px; height: 6px; border-radius: 50%;
            background: var(--color-accent, #8f7cff);
            animation: dispatchpulse 1.4s ease-in-out infinite;
        }
        @keyframes dispatchpulse { 0%, 100% { opacity: 0.35; } 50% { opacity: 1; } }
        .workspacebar button {
            background: rgba(120, 150, 255, 0.12); border: none; color: rgba(232, 236, 244, 0.8);
            border-radius: 8px; padding: 3px 10px; font-size: 11px; cursor: pointer;
        }
        .modebar {
            display: flex; align-items: center; justify-content: center; gap: 6px;
            width: 100%; border: none; cursor: pointer;
            background: rgba(52, 211, 153, 0.12); color: #34d399;
            border-bottom: 1px solid rgba(52, 211, 153, 0.3);
            font-size: 11.5px; font-weight: 600; letter-spacing: 0.02em; padding: 5px 10px;
        }
        .modebar:hover { background: rgba(52, 211, 153, 0.2); }
        .chatwrap { flex: 1; min-height: 0; display: flex; }
        .chatwrap platform-flow-ui { flex: 1; min-height: 0; }
        .approval {
            position: fixed; inset: 0; background: rgba(5, 8, 16, 0.72); z-index: 50;
            display: flex; align-items: center; justify-content: center; padding: 18px;
        }
        .approval .card {
            background: #11152a; border: 1px solid rgba(120, 150, 255, 0.3); border-radius: 16px;
            padding: 18px; max-width: 560px; width: 100%; max-height: 80vh; overflow-y: auto;
        }
        .approval pre {
            background: rgba(0, 0, 0, 0.4); border-radius: 8px; padding: 10px; font-size: 11px;
            overflow-x: auto; color: #a5f3fc; white-space: pre-wrap;
        }
        .approval .row { display: flex; gap: 10px; margin-top: 14px; }
        .approval .yes { flex: 1; background: linear-gradient(120deg, #34d399, #38bdf8); color: #0b0f1c; border: none; padding: 10px; border-radius: 10px; font-weight: 600; cursor: pointer; }
        .approval .no { flex: 1; background: rgba(248, 113, 113, 0.15); color: #fca5a5; border: 1px solid rgba(248, 113, 113, 0.35); padding: 10px; border-radius: 10px; cursor: pointer; }
        .approval .always { width: 100%; margin-top: 8px; background: transparent; color: rgba(232, 236, 244, 0.65); border: 1px dashed rgba(232, 236, 244, 0.25); padding: 8px 10px; border-radius: 10px; font-size: 12.5px; cursor: pointer; transition: color 0.15s, border-color 0.15s; }
        .approval .always:hover { color: rgba(232, 236, 244, 0.95); border-color: rgba(52, 211, 153, 0.6); }
    `;

    override async connectedCallback() {
        super.connectedCallback();
        if (!isTauriDesktop()) {
            this._phase = 'connecting';
            return;
        }
        try {
            this._unlistenApproval = await desktopListenApprovals((req) => {
                this._pendingApprovals.set(req.tool_call_id, { name: req.name, arguments: req.arguments, diff: req.diff ?? null });
                this.requestUpdate();
            });
            this._unlistenEvents = await desktopListenEvents((payload) => {
                const event = payload as { kind?: string; code?: string };
                if (event?.kind === 'auth_callback' && typeof event.code === 'string') {
                    this._handoffCode = event.code;
                    void this._finishExchange();
                }
            });
        } catch {
            // события недоступны — продолжаем без live-апдейтов
        }
        await this._bootstrap();
    }

    override disconnectedCallback() {
        this._unlistenApproval?.();
        this._unlistenEvents?.();
        super.disconnectedCallback();
    }

    /** Локаль chrome — канон платформы: /en префикс → storage → cookie → navigator → ru. */
    private _locale(): string {
        return resolveInitialUiLocale();
    }

    /** Источник бандла: обслуживаемый платформой origin в dev/test, продовый host в bundled Tauri. */
    private _i18nBaseUrl(): string {
        if (this._host !== '') return this._host;
        const origin = window.location.origin;
        if (origin.startsWith('http://') || origin.startsWith('https://')) return origin;
        return LINNEX_PROD_HOST;
    }

    private async _loadI18n() {
        try {
            const response = await fetch(`${this._i18nBaseUrl()}/api/i18n/${this._locale()}`);
            if (!response.ok) return;
            const bundle = await response.json();
            const desktop = bundle?.desktop;
            if (desktop !== null && typeof desktop === 'object') {
                this._i18n = desktop as Record<string, string>;
            }
        } catch {
            // Сеть недоступна — chrome покажет ключи; компаньон без сети всё равно неработоспособен.
        }
    }

    /** Перевод chrome companion (обвязка вокруг платформенного чата); сам чат локализуется пропом locale. */
    private tChrome(key: string): string {
        return this._i18n[key] ?? key;
    }

    private async _bootstrap() {
        await this._loadI18n();
        const profile = await desktopGetAuthProfile();
        if (!profile) {
            this._phase = 'login';
            return;
        }
        this._host = profile.host;
        this._userName = profile.user_name;
        this._companyName = profile.company_name;
        this._apiKey = await desktopGetApiKey();
        const workspace = await desktopGetWorkspace();
        if (!workspace) {
            this._phase = 'workspace';
            return;
        }
        this._workspaceInfo = workspace;
        this._workspacePath = workspace.path;
        try {
            this._permissionMode = await desktopGetPermissionMode();
        } catch {
            this._permissionMode = 'ask';
        }
        await this._loadAgents();
    }

    private async _loadAgents() {
        try {
            // Сервер фильтрует по доступу пользователя — здесь видим ровно тех агентов,
            // которых сотрудник может использовать; limit покрывает крупные каталоги компании.
            const response = await fetch(`${this._host}/flows/api/v1/flows?limit=200`, {
                headers: { Authorization: `Bearer ${this._apiKey}` },
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            const items = Array.isArray(data?.items) ? data.items : Array.isArray(data) ? data : [];
            this._agents = items
                .map((f: Record<string, unknown>) => ({
                    flow_id: String(f.flow_id ?? ''),
                    name: String(f.name ?? f.flow_id ?? ''),
                    description: String(f.description ?? ''),
                    store_card_image_url: typeof f.store_card_image_url === 'string' && f.store_card_image_url !== '' ? f.store_card_image_url : null,
                    hidden: f.hidden === true,
                }))
                .filter((a: AgentCard) => a.flow_id !== '' && a.hidden !== true)
                .sort((a: AgentCard, b: AgentCard) => a.name.localeCompare(b.name, 'ru'));
        } catch {
            this._agents = [];
        }
        // Дефолт платформы — сразу чат: последний выбранный агент, иначе Lara.
        // Picker остаётся в одном клике (кнопка агентов в чате); явный выбор персистентен.
        const known = new Set(this._agents.map((a) => a.flow_id));
        const lastPick = storageGet(COMPANION_AGENT_STORAGE_KEY) ?? '';
        const candidate = known.has(lastPick) ? lastPick : (known.has('lara') ? 'lara' : '');
        if (candidate !== '') {
            await this._openAgent(candidate);
        } else {
            this._phase = 'picker';
        }
        this._startDispatchLoop();
    }

    private async _startBrowserLogin() {
        this._loginBusy = true;
        this._loginError = '';
        try {
            const host = this._host || LINNEX_PROD_HOST;
            this._host = host;
            await desktopBeginLogin(`${host}/desktop-auth`);
        } catch (error) {
            this._loginError = String(error);
        } finally {
            this._loginBusy = false;
        }
    }

    private async _finishExchange() {
        if (!this._handoffCode) return;
        this._loginBusy = true;
        this._loginError = '';
        try {
            await desktopExchangeAuthCode(this._handoffCode);
            this._handoffCode = '';
            await this._bootstrap();
        } catch (error) {
            this._loginError = String(error);
        } finally {
            this._loginBusy = false;
        }
    }

    private async _pickWorkspace() {
        const info = await desktopPickWorkspaceFolder();
        if (info) {
            this._workspaceInfo = info;
            this._workspacePath = info.path;
            await this._loadAgents();
        }
    }

    /** Паспорт рабочей папки уезжает в flow variables: prompt знает ОС/shell/границу локальных tools. */
    private _flowVariables(): Record<string, unknown> | null {
        const info = this._workspaceInfo;
        if (!info) return null;
        return {
            workspace_folder: info.path,
            os_platform: info.os_platform,
            default_shell: info.default_shell,
            git_branch: info.git_branch ?? '',
            workspace_has_agents_md: info.has_agents_md,
        };
    }

    private async _openAgent(flowId: string) {
        this._activeFlowId = flowId;
        storageSet(COMPANION_AGENT_STORAGE_KEY, flowId);
        this._phase = 'chat';
    }

    /** Upload/download в Rust требуют живой контекст: обновляем сессию перед исполнением. */
    private async _syncActiveSession() {
        if (!this._apiKey || !this._activeFlowId) return;
        const ui = this.renderRoot.querySelector('platform-flow-ui') as unknown as { client?: { contextId?: string | null } | null };
        const contextId = ui?.client?.contextId ?? '';
        await desktopSetActiveSession({
            api_key: this._apiKey,
            files_api_base: `${this._host}/flows/api/v1/files`,
            flow_id: this._activeFlowId,
            session_id: `${this._activeFlowId}:${contextId}`,
        });
    }

    /** Стабильное имя устройства для claim-семантики (persisted per install). */
    private _resolveDeviceName(): string {
        if (this._deviceName !== '') return this._deviceName;
        let id = storageGet(COMPANION_DEVICE_STORAGE_KEY) ?? '';
        if (id === '') {
            id = Math.random().toString(36).slice(2, 8);
            storageSet(COMPANION_DEVICE_STORAGE_KEY, id);
        }
        const os = this._workspaceInfo?.os_platform ?? 'desktop';
        this._deviceName = `Linnex Desktop · ${os} · ${id}`;
        return this._deviceName;
    }

    /**
     * Device-routing: фоновый подхват client-tools волн, припаркованных ЛЮБЫМ клиентом владельца —
     * в том числе сессией веб-платформы в браузере. Серверный индекс self-healing, claim атомарен,
     * результаты уходят тем же A2A client_tool_results путём, что и у in-session handler'а.
     */
    private _startDispatchLoop(): void {
        if (this._dispatchTimer !== null) return;
        const tick = () => { void this._pollDispatch(); };
        this._dispatchTimer = window.setInterval(tick, 5000);
        tick();
    }

    private _openChatContextId(): string {
        const ui = this.renderRoot.querySelector('platform-flow-ui') as unknown as { client?: { contextId?: string | null } | null };
        const id = ui?.client?.contextId ?? '';
        if (id !== '') this._ownedContextIds.add(id);
        return id;
    }

    private _pollGateLogged = false;
    /** Контексты сессий, открытых в этом компаньоне: их волны дренит in-session handler,
     * dispatch-петля не конкурирует — иначе двойное исполнение в окне до завершения волны. */
    private _ownedContextIds = new Set<string>();

    private async _pollDispatch(): Promise<void> {
        if (this._dispatchBusy || !this._apiKey || !this._workspaceInfo) {
            if (!this._pollGateLogged && !this._dispatchBusy) {
                this._pollGateLogged = true;
                console.warn('companion: dispatch gate closed', {
                    hasKey: this._apiKey !== null && this._apiKey !== '',
                    hasWorkspace: this._workspaceInfo !== null,
                });
            }
            return;
        }
        this._dispatchBusy = true;
        try {
            const response = await fetch(`${this._host}/flows/api/v1/client-tools/pending`, {
                headers: { Authorization: `Bearer ${this._apiKey}` },
            });
            if (!response.ok) {
                console.warn('companion: dispatch pending HTTP', response.status);
                return;
            }
            const data = await response.json() as { items?: { record: Record<string, unknown>; claimed_by: string | null }[] };
            const items = Array.isArray(data.items) ? data.items : [];
            const openContext = this._openChatContextId();
            for (const item of items) {
                const record = item.record as {
                    task_id: string; context_id: string; session_id: string; flow_id: string;
                    calls: { tool_call_id: string; name: string; arguments: Record<string, unknown>; node_id: string }[];
                };
                // Открытый в этом компаньоне чат сам дренит свои волны через in-session handler —
                // dispatch-петля их не дублирует.
                if (this._ownedContextIds.has(record.context_id)) continue;
                if (openContext !== '' && record.context_id === openContext) continue;
                if (item.claimed_by !== null && item.claimed_by !== this._resolveDeviceName()) continue;
                if (this._activeDispatches.has(record.task_id)) continue;
                void this._executeDispatch(record);
            }
        } catch (error) {
            // сеть/стек недоступен — следующий тик; warn для диагностики в devtools, не для пользователя
            console.warn('companion: dispatch poll failed', error);
        } finally {
            this._dispatchBusy = false;
        }
    }

    private async _executeDispatch(record: {
        task_id: string; context_id: string; session_id: string; flow_id: string;
        calls: { tool_call_id: string; name: string; arguments: Record<string, unknown>; node_id: string }[];
    }): Promise<void> {
        const device = this._resolveDeviceName();
        const label = record.calls.map((c) => c.name.replace(/^local_/, '')).join(', ');
        try {
            const claimResponse = await fetch(`${this._host}/flows/api/v1/client-tools/claim`, {
                method: 'POST',
                headers: { Authorization: `Bearer ${this._apiKey}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({ task_id: record.task_id, device_name: device }),
            });
            if (!claimResponse.ok) {
                console.warn('companion: dispatch claim HTTP', claimResponse.status, record.task_id);
                return;
            }
            const claim = await claimResponse.json() as { granted: boolean };
            if (!claim.granted) {
                console.warn('companion: dispatch claim not granted', record.task_id);
                return;
            }
            console.warn('companion: dispatch claimed', record.task_id);

            this._activeDispatches.set(record.task_id, label);
            this.requestUpdate();
            try {
                // upload/download требуют живого session-контекста исполняемой задачи.
                await desktopSetActiveSession({
                    api_key: this._apiKey ?? '',
                    files_api_base: `${this._host}/flows/api/v1/files`,
                    flow_id: record.flow_id,
                    session_id: record.session_id,
                });
                const results = await desktopExecuteLocalTools(record.calls.map((c) => ({
                    tool_call_id: c.tool_call_id,
                    name: c.name,
                    arguments: c.arguments,
                })));
                const message = buildClientToolResultsMessage({
                    contextId: record.context_id,
                    taskId: record.task_id,
                    results: results.map((r) => ({
                        tool_call_id: r.tool_call_id,
                        content: r.content,
                        is_error: r.is_error === true,
                        files: r.files ?? [],
                    })),
                });
                const body = buildSendMessageBody(message, { streaming: true });
                // POST — коммит resume в durable runtime. Стрим дочитываем до конца:
                // волна живёт в durable runtime независимо, но commit обязан уехать —
                // fire-and-forget обрывался бы закрытием окна/вкладки до отправки.
                try {
                    await consumeA2AStream(
                        {
                            url: `${this._host}/flows/api/v1/${record.flow_id}`,
                            body,
                            headers: { Authorization: `Bearer ${this._apiKey}` },
                            credentials: 'omit',
                        },
                        () => undefined,
                    );
                } catch (error) {
                    console.warn('companion: dispatch results stream failed', record.task_id, error);
                }
            } catch {
                // локальный сбой исполнения — освобождаем claim для retry другим тиком/устройством
                await fetch(`${this._host}/flows/api/v1/client-tools/release`, {
                    method: 'POST',
                    headers: { Authorization: `Bearer ${this._apiKey}`, 'Content-Type': 'application/json' },
                    body: JSON.stringify({ task_id: record.task_id, device_name: device }),
                }).catch(() => undefined);
            }
        } finally {
            this._activeDispatches.delete(record.task_id);
            this.requestUpdate();
        }
    }

    /** Исполнение клиентских инструментов: interrupt flow-ui → Rust IPC → результаты обратно. */
    private _onClientTools = async (interrupt: ClientToolsInterruptWire): Promise<ClientToolExecutionOutcome> => {
        await this._syncActiveSession();
        const calls = interrupt.calls.map((c: DesktopLocalToolCall) => ({
            tool_call_id: c.tool_call_id,
            name: c.name,
            arguments: c.arguments,
        }));
        const results = await desktopExecuteLocalTools(calls);
        return {
            results: results.map((r) => ({
                tool_call_id: r.tool_call_id,
                content: r.content,
                is_error: r.is_error === true,
                files: r.files ?? [],
            })),
        };
    };

    private async _resolveApproval(id: string, decision: 'approve' | 'approve_always' | 'reject') {
        this._pendingApprovals.delete(id);
        if (decision === 'approve_always') {
            // Rust переключает PermissionMode::AllowAll в той же команде; локальное состояние
            // догоняем сразу, чтобы бейдж режима появился без гонки перезагрузки.
            this._permissionMode = 'allow_all';
        }
        this.requestUpdate();
        try {
            await desktopResolveApproval(id, decision);
        } catch {
            // IPC недоступен (веб-превью) — карточка уже скрыта локально
        }
    }

    /** Сброс «разрешить всегда» обратно в режим подтверждений — одним кликом по бейджу. */
    private async _resetPermissionMode() {
        this._permissionMode = 'ask';
        this.requestUpdate();
        try {
            await desktopSetPermissionMode('ask');
        } catch {
            // веб-превью без IPC — режим живёт только в этом рендере
        }
    }

    private async _toggleExpand() {
        this._expanded = !this._expanded;
        await desktopSetWindowMode(this._expanded ? 'expanded' : 'compact');
    }

    private _renderLogin(): TemplateResult {
        return html`
            <div class="center">
                <div class="logo">✦</div>
                <h1>Linnex Desktop</h1>
                <p class="sub">${this.tChrome('login_subtitle')}</p>
                <button class="cta" ?disabled=${this._loginBusy} @click=${() => void this._startBrowserLogin()}>
                    ${this._loginBusy ? this.tChrome('login_waiting') : this.tChrome('login_cta')}
                </button>
                ${this._handoffCode ? html`
                    <button class="ghost" ?disabled=${this._loginBusy} @click=${() => void this._finishExchange()}>${this.tChrome('login_finish')}</button>
                ` : nothing}
                ${this._loginError ? html`<div class="error">${this._loginError}</div>` : nothing}
            </div>
        `;
    }

    private _renderWorkspace(): TemplateResult {
        return html`
            <div class="center">
                <div class="logo">⌂</div>
                <h1>${this.tChrome('workspace_title')}</h1>
                <p class="sub">${this.tChrome('workspace_subtitle')}</p>
                <button class="cta" @click=${() => void this._pickWorkspace()}>${this.tChrome('workspace_cta')}</button>
            </div>
        `;
    }

    private _renderPicker(): TemplateResult {
        const query = this._agentFilter.trim().toLowerCase();
        const visible = query === ''
            ? this._agents
            : this._agents.filter((a) =>
                a.name.toLowerCase().includes(query) || a.description.toLowerCase().includes(query));
        return html`
            <div class="pickerhead">
                <div class="pickertitle">${this.tChrome('picker_title')}</div>
                <input
                    class="pickersearch"
                    type="search"
                    placeholder=${this.tChrome('picker_search')}
                    .value=${this._agentFilter}
                    @input=${(e: InputEvent) => { this._agentFilter = (e.target as HTMLInputElement).value; }}
                />
            </div>
            <div class="cards">
                ${visible.length === 0 ? html`<div class="emptyagents">${this._agents.length === 0 ? this.tChrome('picker_empty') : this.tChrome('picker_not_found')}</div>` : nothing}
                ${visible.map((agent) => html`
                    <button class="agent-card" @click=${() => void this._openAgent(agent.flow_id)}>
                        <div class="avatar">${agent.store_card_image_url ? html`<img src=${agent.store_card_image_url} width="40" height="40" style="border-radius:12px;object-fit:cover" @error=${(e: Event) => { (e.target as HTMLImageElement).style.display = 'none'; }} />` : '✦'}</div>
                        <div class="meta">
                            <div class="name">${agent.name}</div>
                            <div class="desc">${agent.description}</div>
                        </div>
                    </button>
                `)}
            </div>
        `;
    }

    private _renderApproval(): TemplateResult | typeof nothing {
        const entries = [...this._pendingApprovals.entries()];
        const first = entries[0];
        if (first === undefined) return nothing;
        const [id, approval] = first;
        return html`
            <div class="approval">
                <div class="card">
                    <h3 style="margin-top:0">${this.tChrome('approval_title')}</h3>
                    <div style="font-size:13px;color:rgba(232,236,244,0.75)"><b>${approval.name}</b></div>
                    ${approval.arguments.command ? html`<pre>${approval.arguments.command}</pre>` : nothing}
                    ${approval.diff ? html`<pre>${approval.diff}</pre>` : nothing}
                    ${!approval.diff && !approval.arguments.command ? html`<pre>${JSON.stringify(approval.arguments, null, 2)}</pre>` : nothing}
                    <div class="row">
                        <button class="yes" @click=${() => void this._resolveApproval(id, 'approve')}>${this.tChrome('approval_allow')}</button>
                        <button class="no" @click=${() => void this._resolveApproval(id, 'reject')}>${this.tChrome('approval_deny')}</button>
                    </div>
                    <button class="always" title=${this.tChrome('approval_always_hint')} @click=${() => void this._resolveApproval(id, 'approve_always')}>
                        ${this.tChrome('approval_allow_always')}
                    </button>
                </div>
            </div>
        `;
    }

    override render(): TemplateResult {
        return html`
            <div class="shell">
                <div class="dragbar">
                    <div class="dot"></div>
                    <div class="title">Linnex · ${this._companyName || 'Desktop'}</div>
                    <button @click=${() => void this._toggleExpand()} title=${this.tChrome('expand_toggle')}>${this._expanded ? '⊡' : '⊞'}</button>
                </div>
                ${this._permissionMode === 'allow_all' ? html`
                <button class="modebar" title=${this.tChrome('mode_allow_all_hint')} @click=${() => void this._resetPermissionMode()}>
                    ⚡ ${this.tChrome('mode_allow_all_badge')}
                </button>` : nothing}
                ${this._activeDispatches.size > 0 ? html`
                <div class="dispatchbar" title=${this.tChrome('dispatch_hint')}>
                    <span class="pulse"></span>
                    <span>${this.tChrome('dispatch_executing')}: ${[...this._activeDispatches.values()].join(' · ')}</span>
                </div>` : nothing}
                <div class="body">
                    ${this._phase === 'loading' ? html`<div class="center"><p class="sub">${this.tChrome('loading')}</p></div>` : nothing}
                    ${this._phase === 'connecting' ? html`<div class="center"><p class="sub">${this.tChrome('outside_desktop')}</p></div>` : nothing}
                    ${this._phase === 'login' ? this._renderLogin() : nothing}
                    ${this._phase === 'workspace' ? this._renderWorkspace() : nothing}
                    ${this._phase === 'picker' ? this._renderPicker() : nothing}
                    ${this._phase === 'chat' ? html`
                        <div class="workspacebar">
                            <span class="path">${this._workspacePath}</span>
                            <button @click=${() => { this._phase = 'picker'; }}>${this.tChrome('chat_agents_button')}</button>
                        </div>
                        <div class="chatwrap"><platform-flow-ui
                            flow-id=${this._activeFlowId}
                            base-url="${this._host}/flows"
                            credentials="omit"
                            display="page"
                            theme="auto"
                            locale=${this._locale()}
                            .getRequestHeaders=${() => ({ Authorization: `Bearer ${this._apiKey}` })}
                            .getExtraMetadataVariables=${() => this._flowVariables()}
                            .clientToolsHandler=${this._onClientTools}
                        ></platform-flow-ui></div>
                    ` : nothing}
                </div>
            </div>
            ${this._renderApproval()}
        `;
    }
}

customElements.define('companion-shell', CompanionShell);

declare global {
    interface HTMLElementTagNameMap {
        'companion-shell': CompanionShell;
    }
}
