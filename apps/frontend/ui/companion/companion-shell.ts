/**
 * Окно Linnex Desktop: вход → выбор агента → чат. Данные — только Rust IPC (`tauri-desktop-bridge`),
 * чат — штатный `<platform-flow-ui>` с пикером модели и исполнителем локальных инструментов.
 * Волны сессий веб-платформы Rust исполняет фоном; окно показывает их карточки подтверждения.
 */

import '@platform/lib/components/fields/platform-field.js';
import { deepFindFocusable } from '@platform/lib/components/fields/platform-field-shell.js';
import { rowMeta } from '@platform/lib/styles/shared/records.styles.js';
import { css, html, nothing, type PropertyDeclarations, type PropertyValues, type TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import { localApprovalStyles, renderLocalApproval } from '@platform/lib/components/flow-ui-local-approval.js';
import { leaveChatWorkspace } from '@platform/lib/components/flow-ui-workspace.js';
import '@platform/lib/components/flow-ui-assistant-create.js';
import type { AssistantCreateRequest } from '@platform/lib/events/wire/flows.gen.js';
import { flowUIMediaSrc } from '@platform/lib/flow-ui/runtime/agent-identity-image.js';
import { chatProfileKey } from '@platform/lib/components/llm/llm-selection.js';
import { flowUIText } from '@platform/lib/flow-ui/utils/text.js';
import { createCompanyAssistant } from '@platform/lib/flow-ui/runtime/create-assistant.js';
import type { ChatSession } from '@platform/lib/flow-ui/runtime/session-page.js';
import { flowUIGlyph } from '@platform/lib/flow-ui/utils/glyph.js';
import { BRAND_LOGO_PATH } from '@platform/lib/flow-ui/shell/brand-logo.js';
import type { ClientToolsHandler } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';
import type { ClientToolsInterruptWire } from '@platform/lib/flow-ui/runtime/client-tools-interrupt.js';
import { resolveInitialUiLocale } from '@platform/lib/utils/i18n-initial-locale.js';
import { storageGet, storageGetJson, storageRemove, storageSet, storageSetJson } from '@platform/lib/utils/platform-storage.js';
import { syncPlatformThemeDom } from '@platform/lib/utils/platform-theme-dom.js';
import { chatObservationUrl, type ChatObservation } from '@platform/lib/utils/chat-observability.js';
import { companyWebOrigin } from '@platform/lib/utils/company-url.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import {
    desktopErrorKind,
    desktopErrorText,
    desktopEvents,
    desktopIpc,
    type ApprovalDecision,
    type ApprovalRequest,
    type Credentials,
    type FlowSummary,
    type McpClient,
    type McpNext,
    type PermissionMode,
    type WorkspaceInfo,
    type RepositoryAction,
} from '@platform/lib/utils/tauri-desktop-bridge.js';
import { connectionStyles, renderConnections } from './mcp-connections.js';
import desktopEn from '../../../../core/i18n/translations/en/desktop.json' with { type: 'json' };
import desktopRu from '../../../../core/i18n/translations/ru/desktop.json' with { type: 'json' };

type DesktopTextKey = keyof typeof desktopRu;

const MCP_NEXT: Readonly<Record<McpNext, DesktopTextKey>> = {
    CatalogRead: 'mcp_catalog_read',
    CheckCatalog: 'mcp_check',
    ConfirmInEditor: 'mcp_editor',
    CopilotLogin: 'mcp_copilot_login',
    ClaudeLogin: 'mcp_claude',
    OpenCodeLogin: 'mcp_opencode',
};

/** Строки окна — бандл `desktop`, вшитый в сборку: окно работает до входа и без сети. */
const DESKTOP_TEXT: Readonly<Record<'ru' | 'en', Readonly<Record<DesktopTextKey, string>>>> = {
    ru: desktopRu,
    en: desktopEn,
};

/** Солнце — filled-форма платформенной иконки (assets/icons/sun.svg), инлайн: окно работает без сети.
 *  Цвета глифов — пиктографическая идентичность (как лого бренда), а не поверхность UI: токены темы
 *  не применяются осознанно, amber/indigo читаются на обеих темах и постоянны между ними. */
const SUN_ICON = html`<svg viewBox="0 -960 960 960" aria-hidden="true"><path fill="var(--warning)" d="M565-395q35-35 35-85t-35-85q-35-35-85-35t-85 35q-35 35-35 85t35 85q35 35 85 35t85-35Zm-226.5 56.5Q280-397 280-480t58.5-141.5Q397-680 480-680t141.5 58.5Q680-563 680-480t-58.5 141.5Q563-280 480-280t-141.5-58.5ZM200-440H40v-80h160v80Zm720 0H760v-80h160v80ZM440-760v-160h80v160h-80Zm0 720v-160h80v160h-80ZM256-650l-101-97 57-59 96 100-52 56Zm492 496-97-101 53-55 101 97-57 59Zm-98-550 97-101 59 57-100 96-56-52ZM154-212l101-97 55 53-97 101-59-57Zm326-268Z"/></svg>`;
/** Полумесяц — filled-форма платформенной иконки (assets/icons/moon.svg), indigo ночного неба. */
const MOON_ICON = html`<svg viewBox="0 -960 960 960" aria-hidden="true"><path fill="var(--accent)" d="M480-120q-150 0-255-105T120-480q0-150 105-255t255-105q14 0 27.5 1t26.5 3q-41 29-65.5 75.5T444-660q0 90 63 153t153 63q55 0 101-24.5t75-65.5q2 13 3 26.5t1 27.5q0 150-105 255T480-120Zm0-80q88 0 158-48.5T740-375q-20 5-40 8t-40 3q-123 0-209.5-86.5T364-660q0-20 3-40t8-40q-78 32-126.5 102T200-480q0 116 82 198t198 82Zm-10-270Z"/></svg>`;
/** Системный режим — солнце за полумесяцем (затмение): авто-слежение за ОС.
 *  Nested svg с собственным viewBox масштабирует знаки в свои квадранты без transform-математики;
 *  луна перекрывает край солнца — единый глиф, а не два разрозненных. */
const SYSTEM_ICON = html`<svg viewBox="0 -960 960 960" aria-hidden="true"><svg x="-60" y="-960" width="620" height="620" viewBox="0 -960 960 960"><path fill="var(--warning)" d="M565-395q35-35 35-85t-35-85q-35-35-85-35t-85 35q-35 35-35 85t35 85q35 35 85 35t85-35Zm-226.5 56.5Q280-397 280-480t58.5-141.5Q397-680 480-680t141.5 58.5Q680-563 680-480t-58.5 141.5Q563-280 480-280t-141.5-58.5ZM200-440H40v-80h160v80Zm720 0H760v-80h160v80ZM440-760v-160h80v160h-80Zm0 720v-160h80v160h-80ZM256-650l-101-97 57-59 96 100-52 56Zm492 496-97-101 53-55 101 97-57 59Zm-98-550 97-101 59 57-100 96-56-52ZM154-212l101-97 55 53-97 101-59-57Zm326-268Z"/></svg><svg x="400" y="-580" width="600" height="600" viewBox="0 -960 960 960"><path fill="var(--accent)" d="M480-120q-150 0-255-105T120-480q0-150 105-255t255-105q14 0 27.5 1t26.5 3q-41 29-65.5 75.5T444-660q0 90 63 153t153 63q55 0 101-24.5t75-65.5q2 13 3 26.5t1 27.5q0 150-105 255T480-120Zm0-80q88 0 158-48.5T740-375q-20 5-40 8t-40 3q-123 0-209.5-86.5T364-660q0-20 3-40t8-40q-78 32-126.5 102T200-480q0 116 82 198t198 82Zm-10-270Z"/></svg></svg>`;

const THEME_STORAGE_KEY = platformStorageKey('frontend', 'companion.theme');
/** Ручной выбор темы окна; отсутствие ключа — следовать системе. */
type ThemeMode = 'system' | 'light' | 'dark';
/** Lara — ассистент платформы по умолчанию, пока пользователь не выбрал другого агента. */
const DEFAULT_AGENT_ID = 'lara';

/** Ключ карты включает сервер, компанию, пользователя и тип сохранённого выбора. */
const CONTEXTS_STORAGE_KEY = platformStorageKey('frontend', 'companion.contexts');

function readContextMap(): Record<string, string> {
    const raw = storageGetJson(CONTEXTS_STORAGE_KEY);
    if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) return {};
    const map: Record<string, string> = {};
    for (const [key, value] of Object.entries(raw)) {
        if (typeof value === 'string') map[key] = value;
    }
    return map;
}

type ShellPhase = 'loading' | 'error' | 'login' | 'picker' | 'create' | 'chat';

export class CompanionShell extends PlatformElement {
    static override properties: PropertyDeclarations = {
        _phase: { state: true },
        _fatal: { state: true },
        _notice: { state: true },
        _sessionExpired: { state: true },
        _loginBusy: { state: true },
        _credentials: { state: true },
        _agents: { state: true },
        _mcpClients: { state: true },
        _connecting: { state: true },
        _agentFilter: { state: true },
        _activeFlowId: { state: true },
        _contextId: { state: true },
        _workspace: { state: true },
        _approvals: { state: true },
        _permissionMode: { state: true },
        _installedVersion: { state: true },
        _themeMode: { state: true },
    };

    declare private _phase: ShellPhase;
    declare private _fatal: string;
    declare private _notice: { role: 'alert' | 'status'; text: string } | null;
    declare private _sessionExpired: boolean;
    declare private _loginBusy: boolean;
    declare private _mcpClients: McpClient[];
    declare private _connecting: McpClient | null;
    declare private _credentials: Credentials | null;
    declare private _agents: FlowSummary[];
    declare private _agentFilter: string;
    declare private _activeFlowId: string;
    declare private _contextId: string;
    declare private _workspace: WorkspaceInfo | null;
    declare private _approvals: ApprovalRequest[];
    declare private _permissionMode: PermissionMode;
    declare private _installedVersion: string;
    declare private _themeMode: ThemeMode;
    private readonly _locale: 'ru' | 'en';
    private _workspaceRequest = 0;
    private _branchId = 'default';
    private _projectId: string | null | undefined;
    private _clientTools: ClientToolsHandler | null = null;
    private readonly _unlisten: (() => void)[] = [];
    private readonly _lightScheme = window.matchMedia('(prefers-color-scheme: light)');

    constructor() {
        super();
        this._phase = 'loading';
        this._fatal = '';
        this._notice = null;
        this._loginBusy = false;
        this._mcpClients = [];
        this._connecting = null;
        this._credentials = null;
        this._agents = [];
        this._agentFilter = '';
        this._activeFlowId = '';
        this._contextId = '';
        this._workspace = null;
        this._approvals = [];
        this._permissionMode = 'ask';
        this._installedVersion = '';
        this._themeMode = 'system';
        this._locale = resolveInitialUiLocale() === 'en' ? 'en' : 'ru';
    }

    static override styles = css`
        :host {
            display: flex;
            flex-direction: column;
            height: 100vh;
            height: 100dvh;
            font-family: var(--font-sans);
            color: var(--text-primary);
            background: var(--bg-primary);
        }
        button { font: inherit; color: inherit; }
        :is(button, summary):focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
        .bar .agent-switch .fu-glyph { flex: none; }
        .bar, .account, .bar .agent-switch {
            display: flex; align-items: center; gap: var(--space-2); min-width: 0;
        }
        flow-ui-workspace { background: var(--bg-surface); }
        .bar { padding: var(--space-2) var(--space-3); }
        .bar .agent-switch { margin-inline-end: auto; font-size: var(--text-base); font-weight: var(--font-semibold); }
        .bar .agent-switch span, .account span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .fu-glyph { filter: var(--flow-ui-glyph-filter); }
        :is(.bar, .account) button.chip {
            background: transparent; border: none; border-radius: var(--radius-full);
            padding: var(--space-2); width: auto; height: auto;
        }
        :is(.bar, .account) button.chip:hover { background: var(--bg-tertiary); }
        .account { padding: var(--space-3) 0 0 var(--space-2); border-top: 1px solid var(--border-subtle); }
        .account > img { flex: none; width: 28px; height: 28px; border-radius: var(--radius-full); background: var(--flow-ui-logo-disc-bg); }
        .account div { flex: 1; min-width: 0; }
        .account button.chip {
            display: inline-flex; align-items: center; justify-content: center;
            flex: none; width: 36px; height: 36px; padding: 0;
        }
        .account span { display: block; font-size: var(--text-sm); font-weight: var(--font-medium); }
        .account span + span { font-size: var(--text-xs); color: var(--text-secondary); }
        @media (max-width: 600px), (pointer: coarse) {
            .bar { padding-inline: var(--space-1); gap: 0; }
            :is(.bar, .account) button.chip { min-height: var(--control-min-tap-target); min-width: var(--control-min-tap-target); }
        }
        @container (max-width: 380px) {
            .bar { padding-inline: 0; }
            .bar button.agent-switch { padding-inline: var(--space-1); gap: var(--space-1); }
        }
        .chip {
            border: 1px solid var(--border-default); background: var(--bg-surface);
            border-radius: var(--radius-full); padding: var(--space-1) var(--space-3);
            font-size: var(--text-xs); cursor: pointer;
        }
        .chip:hover { border-color: var(--border-strong); color: var(--text-primary); }
        .chip.theme {
            display: inline-flex; align-items: center; justify-content: center;
            width: 32px; height: 32px; padding: 0; border-radius: var(--radius-full);
            color: var(--text-secondary);
            transition: border-color var(--duration-fast) ease, color var(--duration-fast) ease,
                background-color var(--duration-fast) ease;
        }
        .chip.theme:hover { color: var(--text-primary); background: var(--bg-elevated); }
        .chip.theme svg { width: 20px; height: 20px; }
        .chip.theme svg svg { width: 100%; height: 100%; }
        .visually-hidden {
            position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
            overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0;
        }
        .themecorner { position: absolute; top: var(--space-4); right: var(--space-4); z-index: 1; }
        .banner {
            display: flex; align-items: center; gap: var(--space-3);
            padding: var(--space-2) var(--space-3); font-size: var(--text-sm);
            border-bottom: 1px solid var(--border-subtle);
        }
        .banner span { flex: 1; min-width: 0; overflow-wrap: anywhere; }
        .banner.mode { background: var(--success-bg); color: var(--success); cursor: pointer; border: none; width: 100%; text-align: left; }
        .banner.notice[role=alert] { background: var(--error-bg); color: var(--error); }
        .banner.notice[role=status] { background: var(--success-bg); color: var(--success); }
        .banner.update { background: var(--accent-subtle); }
        .body { position: relative; flex: 1; min-height: 0; display: flex; flex-direction: column; }
        .center {
            flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
            gap: var(--space-4); padding: var(--space-8); text-align: center;
        }
        .center img {
            width: 64px; height: 64px; border-radius: 50%; padding: var(--space-2);
            background: var(--flow-ui-logo-disc-bg); box-shadow: var(--glass-shadow-medium);
        }
        h1 { margin: 0; font-size: var(--text-2xl); font-weight: var(--font-semibold); }
        .sub { margin: 0; max-width: 340px; color: var(--text-secondary); font-size: var(--text-sm); line-height: 1.5; }
        .cta {
            border: none; border-radius: var(--radius-full); padding: var(--space-3) var(--space-6);
            min-height: var(--control-min-tap-target); min-width: min(100%, 220px); transition: var(--motion-transition-interactive);
            background: var(--accent); color: var(--text-on-accent); font-weight: var(--font-semibold); cursor: pointer;
        }
        .cta:hover:not(:disabled) { background: var(--accent-hover); }
        .cta:disabled { opacity: 0.6; cursor: default; }
        .error { color: var(--error); font-size: var(--text-sm); max-width: 420px; overflow-wrap: anywhere; }
        ${connectionStyles}
        flow-ui-workspace[inert] { visibility: hidden; position: absolute; inset: 0; }
        .picker, .assistant-editor { width: min(100%, 760px); margin-inline: auto; box-sizing: border-box; overflow-y: auto; }
        .picker { padding: clamp(16px, 5vh, 60px) var(--space-4) var(--space-4); }
        .pickerhead { display: flex; flex-direction: column; gap: var(--space-3); margin-bottom: var(--space-4); }
        .picker .integrations { margin-top: var(--space-4); border-top: 1px solid var(--border-subtle); max-height: none; }
        .picker .back { align-self: flex-start; margin-inline-start: calc(-1 * var(--space-2)); }
        .picker .back, .agent { display: flex; align-items: center; cursor: pointer; }
        .picker .back {
            gap: var(--space-1); padding: var(--space-2); background: transparent; border: 0;
            color: var(--text-secondary); font-size: var(--text-sm); border-radius: var(--radius-full);
        }
        .picker .back:hover { color: var(--text-primary); background: var(--bg-tertiary); }
        @media (pointer: coarse), (max-width: 560px) { .picker .back { min-height: var(--control-min-tap-target); } }
        .assistant-editor { padding: var(--space-5); }
        .pickerrow { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: var(--space-2); }
        .pickertitle { margin: 0; font-size: var(--text-lg); font-weight: var(--font-semibold); }
        .cards { display: flex; flex-direction: column; gap: var(--space-2); }
        .empty { padding: var(--space-6) var(--space-2); text-align: center; color: var(--text-tertiary); font-size: var(--text-sm); }
        .agent {
            gap: var(--space-3); width: 100%; text-align: start;
            padding: var(--space-3); border-radius: var(--radius-lg);
            border: 1px solid var(--border-subtle); background: var(--bg-surface);
        }
        .agent:hover { border-color: var(--border-strong); background: var(--bg-elevated); }
        .agent[aria-current] { border-color: var(--accent); background: var(--accent-subtle); }
        .agent > .fu-glyph { flex: none; margin-inline-start: auto; opacity: .55; }
        .agent:is([aria-current], :hover, :focus-visible) > .fu-glyph { opacity: 1; }
        .avatar {
            flex: 0 0 auto; width: 40px; height: 40px; border-radius: var(--radius-md); overflow: hidden;
            display: flex; align-items: center; justify-content: center;
            background: var(--accent-subtle); color: var(--accent); font-weight: var(--font-semibold);
        }
        .avatar img { width: 100%; height: 100%; object-fit: cover; }
        .agent .meta { min-width: 0; overflow-wrap: anywhere; }
        .agent .name { font-weight: var(--font-semibold); font-size: var(--text-sm); }
        .agent .desc { ${rowMeta} }
        ${localApprovalStyles}
    `;

    override connectedCallback() {
        super.connectedCallback();
        this._applyScheme();
        this._lightScheme.addEventListener('change', this._applyScheme);
        void this._start();
    }

    override disconnectedCallback() {
        this._lightScheme.removeEventListener('change', this._applyScheme);
        for (const unlisten of this._unlisten.splice(0)) unlisten();
        super.disconnectedCallback();
    }

    private readonly _applyScheme = () => {
        const stored = storageGet(THEME_STORAGE_KEY);
        const override: ThemeMode = stored === 'light' || stored === 'dark' ? stored : 'system';
        this._themeMode = override;
        syncPlatformThemeDom(override === 'system'
            ? this._lightScheme.matches ? 'light' : 'dark'
            : override);
    };

    private _cycleTheme() {
        const order: readonly ThemeMode[] = ['system', 'light', 'dark'];
        const next = order[(order.indexOf(this._themeMode) + 1) % order.length];
        if (next === undefined) throw new Error('companion: theme cycle out of range');
        if (next === 'system') storageRemove(THEME_STORAGE_KEY);
        else storageSet(THEME_STORAGE_KEY, next);
        this._applyScheme();
    }

    private _renderThemeToggle(): TemplateResult {
        const label = this._themeMode === 'light'
            ? this._text('theme_light')
            : this._themeMode === 'dark'
                ? this._text('theme_dark')
                : this._text('theme_system');
        const icon = this._themeMode === 'light'
            ? SUN_ICON
            : this._themeMode === 'dark'
                ? MOON_ICON
                : SYSTEM_ICON;
        return html`<button class="chip theme" title="${label}. ${this._text('theme_toggle_hint')}"
            aria-label="${label}. ${this._text('theme_toggle_hint')}"
            @click=${() => this._cycleTheme()}>${icon}<span class="visually-hidden">${label}</span></button>`;
    }

    private _text(key: DesktopTextKey, vars: Readonly<Record<string, string>> = {}): string {
        return DESKTOP_TEXT[this._locale][key].replace(/\{(\w+)\}/g, (match: string, name: string) => vars[name] ?? match);
    }

    private async _start() {
        try {
            this._unlisten.push(
                await desktopEvents.onApprovalRequest((request) => { this._approvals = [...this._approvals, request]; }),
                await desktopEvents.onApprovalExpired((approvalId) => {
                    this._approvals = this._approvals.filter((request) => request.approval_id !== approvalId);
                }),
                await desktopEvents.onPermissionMode(() => {
                    const project = this._projectId;
                    if (project !== undefined) void this._act(() => this._refreshMode(project, this._workspaceRequest));
                }),
                await desktopEvents.onUpdateInstalled((version) => { this._installedVersion = version; }),
                await desktopEvents.onSessionExpired(() => { this._expelToLogin(); }),
            );
            await desktopIpc.setTrayLabels(this._text('tray_open'), this._text('tray_quit'));
            const deviceName = await desktopIpc.getDeviceName();
            this._clientTools = deviceName ? {
                deviceName,
                leaseScope: () => this._key('local_leases'),
                workspaceRevision: () => this._workspace?.revision ?? 'unbound',
                execute: (interrupt, projectId, taskId, leaseId) => this._executeLocalTools(interrupt, projectId, taskId, leaseId),
                cancel: leaseId => this._act(() => desktopIpc.cancelLocalTools(leaseId)),
            } : null;
        } catch (error) {
            this._fatal = desktopErrorText(error);
            this._phase = 'error';
            return;
        }
        await this._bootstrap();
    }

    /** Сессия, папка и агенты; ошибка показывается экраном с повтором. */
    private async _bootstrap() {
        this._phase = 'loading';
        try {
            this._credentials = await desktopIpc.getSession();
            if (this._credentials === null) {
                this._phase = 'login';
                return;
            }
            await this._enter();
        } catch (error) {
            if (this._isSessionError(error)) {
                this._expelToLogin();
                return;
            }
            this._fatal = desktopErrorText(error);
            this._phase = 'error';
        }
    }

    private async _enter() {
        this._workspace = null;
        this._projectId = undefined;
        const session = this._credentials;
        void desktopIpc.mcpClients().then(clients => {
            if (session === this._credentials) this._mcpClients = clients;
        }).catch(() => {
            if (session === this._credentials) this._notice = { role: 'alert', text: this._text('mcp_detection_failed') };
        });
        const agents = await desktopIpc.listAgents();
        this._agents = agents
            .filter((agent) => !agent.hidden)
            .sort((left, right) => left.name.localeCompare(right.name, this._locale));
        const known = new Set(this._agents.map((agent) => agent.flow_id));
        const lastPick = readContextMap()[this._key()];
        if (lastPick && known.has(lastPick)) this._openAgent(lastPick);
        else if (known.has(DEFAULT_AGENT_ID)) this._openAgent(DEFAULT_AGENT_ID);
        else this._phase = 'picker';
    }

    /** Ошибка действия пользователя — баннер над текущим экраном. */
    private async _act(action: () => Promise<void>) {
        this._notice = null;
        try {
            await action();
        } catch (error) {
            if (this._isSessionError(error)) {
                this._expelToLogin();
                return;
            }
            if (desktopErrorKind(error) === 'login_cancelled') return;
            this._notice = { role: 'alert', text: desktopErrorKind(error) === 'login' ? this._text('login_retry') : desktopErrorText(error) };
        }
    }

    /** При смене профиля закрываем и ожидающие подтверждения, и текущий чат. */
    private _clearProfile(): void {
        this._workspaceRequest++;
        this._mcpClients = [];
        this._connecting = null;
        this._credentials = null;
        this._approvals = [];
        this._permissionMode = 'ask';
        this._activeFlowId = '';
        this._branchId = 'default';
        this._contextId = '';
        this._workspace = null;
        this._projectId = undefined;
        this._agentFilter = '';
        this._agents = [];
    }

    private _expelToLogin(): void {
        this._clearProfile();
        this._sessionExpired = true;
        this._notice = null;
        this._loginBusy = false;
        this._phase = 'login';
    }

    /** kind отказа IPC — сессионный: операции бессмысленны до повторного входа. */
    private _isSessionError(error: unknown): boolean {
        const kind = desktopErrorKind(error);
        return kind === 'unauthorized' || kind === 'not_signed_in';
    }

    private async _login() {
        if (this._loginBusy) return;
        this._loginBusy = true;
        await this._act(async () => {
            this._credentials = await desktopIpc.login();
            this._sessionExpired = false;
            await this._enter();
        });
        this._loginBusy = false;
        await this.updateComplete;
        if (this._phase === 'login') this.renderRoot.querySelector<HTMLButtonElement>('.cta')?.focus();
    }

    private async _logout() {
        await this._act(async () => {
            await desktopIpc.logout();
            this._clearProfile();
            this._sessionExpired = false;
            this._phase = 'login';
        });
    }

    private async _refreshMode(projectId: string | null, request: number) {
        const mode = await desktopIpc.getPermissionMode(projectId);
        if (request === this._workspaceRequest) this._permissionMode = mode;
    }

    private _acceptWorkspace(info: WorkspaceInfo) {
        if (typeof info?.workspace_folder !== 'string' || !info.workspace_folder
            || typeof info.revision !== 'string' || !info.revision) {
            this._workspace = null;
            this._permissionMode = 'ask';
            throw new Error(this._text('folder_retry'));
        }
        this._workspace = info;
    }

    private async _repository(workspace: WorkspaceInfo, action: RepositoryAction) {
        const project = this._projectId;
        if (project === undefined || workspace !== this._workspace) throw new Error('Workspace changed');
        const request = ++this._workspaceRequest;
        const review = await desktopIpc.repository(project, workspace.revision, action);
        if (request !== this._workspaceRequest || workspace !== this._workspace) throw new Error('Workspace changed');
        this._acceptWorkspace(review.workspace);
        if (review.workspace.revision !== workspace.revision) {
            this._permissionMode = 'ask';
            await this._refreshMode(project, request);
        }
        return review;
    }

    private async _revokeWorkspace(workspace: WorkspaceInfo) {
        const project = this._projectId;
        if (project === undefined || workspace !== this._workspace) return;
        const request = ++this._workspaceRequest;
        await this._act(async () => {
            await desktopIpc.revokeWorkspace(project, workspace.revision);
            if (request !== this._workspaceRequest) return;
            this._workspace = null;
            this._permissionMode = 'ask';
        });
    }

    private async _loadWorkspace(projectId: string | null | undefined, pick = false) {
        const request = ++this._workspaceRequest;
        if (!pick) {
            this._projectId = projectId;
            this._workspace = null;
            this._permissionMode = 'ask';
        }
        if (projectId === undefined) return;
        await this._act(async () => {
            const info = pick ? await desktopIpc.pickWorkspaceFolder(projectId) : await desktopIpc.getWorkspace(projectId);
            if (request !== this._workspaceRequest || (pick && info === null)) return;
            if (info !== null) this._acceptWorkspace(info);
            await this._refreshMode(projectId, request);
        });
    }

    private _key(...parts: string[]): string {
        const profile = this._credentials;
        if (!profile) throw new Error('companion: missing profile');
        return chatProfileKey(profile.host, profile.account.company_id, profile.account.user_id, ...parts);
    }

    private _rememberAgent() {
        const map = readContextMap();
        map[this._key()] = this._activeFlowId;
        storageSetJson(CONTEXTS_STORAGE_KEY, map);
    }

    private _pickerKeys(event: KeyboardEvent) {
        if (event.isComposing || event.defaultPrevented || event.key !== 'Escape') return;
        event.preventDefault();
        if (this._agentFilter) this._agentFilter = '';
        else if (this._activeFlowId) this._openAgent(this._activeFlowId);
    }

    private _openAgent(flowId: string) {
        this._agentFilter = '';
        if (this._phase === 'picker' && flowId === this._activeFlowId) {
            this._phase = 'chat';
            return;
        }
        void this._loadWorkspace(undefined);
        this._activeFlowId = flowId;
        const map = readContextMap();
        this._branchId = map[this._key(flowId)] || 'default';
        this._contextId = map[this._key(flowId, this._branchId)] ?? '';
        this._rememberAgent();
        this._phase = 'chat';
    }

    private _onOpenObservability(event: CustomEvent<ChatObservation>) {
        const chat = event.currentTarget;
        const credentials = this._credentials;
        if (!credentials || !(chat instanceof PlatformFlowUI) || chat.contextId !== event.detail.contextId) return;
        const url = chatObservationUrl(chat.platformUiOrigin, chat.flowId, chat.branchId, event.detail);
        window.open(url, '_blank', 'noopener,noreferrer');
    }

    /** Первый кадр чата несёт фактический contextId — фиксируем его для перезапуска окна. */
    private _onChatReady(event: CustomEvent) {
        const credentials = this._credentials;
        const contextId = event.detail?.contextId;
        if (credentials === null || typeof contextId !== 'string' || contextId === '') return;
        const source = event.target;
        if (source instanceof PlatformFlowUI && source.flowId !== this._activeFlowId) return;
        this._contextId = contextId;
        const map = readContextMap();
        map[this._key(this._activeFlowId)] = this._branchId;
        map[this._key(this._activeFlowId, this._branchId)] = contextId;
        storageSetJson(CONTEXTS_STORAGE_KEY, map);
    }

    /** Паспорт рабочей папки — переменные хода: промпт знает ОС, shell и границу локальных инструментов. */
    private _flowVariables(): Record<string, unknown> | null {
        const workspace = this._workspace;
        if (workspace === null) return null;
        const variables: Record<string, unknown> = {
            workspace_folder: '.',
            os_platform: workspace.os_platform,
            default_shell: workspace.default_shell,
            workspace_has_agents_md: workspace.workspace_has_agents_md,
        };
        if (workspace.git_branch !== null) variables.git_branch = workspace.git_branch;
        return variables;
    }

    /** Волна открытого чата исполняется ядром; без папки инструменты вернут агенту ошибку сами. */
    private async _executeLocalTools(interrupt: ClientToolsInterruptWire, projectId: string | null, taskId?: string | null, leaseId?: string) {
        const chat = this.renderRoot.querySelector('platform-flow-ui');
        if (!leaseId || !taskId || !(chat instanceof PlatformFlowUI) || chat.contextId === '') throw new Error('companion: chat context is not open');
        return desktopIpc.executeLocalTools(this._activeFlowId, chat.contextId, interrupt.calls, projectId, taskId, leaseId);
    }

    private async _resolveApproval(request: ApprovalRequest, decision: ApprovalDecision) {
        this._approvals = this._approvals.filter((pending) => pending !== request);
        await this._act(() => desktopIpc.resolveApproval(request.approval_id, decision));
    }

    private async _setPermissionMode(mode: PermissionMode) {
        await this._act(async () => {
            const project = this._projectId;
            if (project === undefined) return;
            const request = this._workspaceRequest;
            await desktopIpc.setPermissionMode(mode, project);
            if (request === this._workspaceRequest) this._permissionMode = mode;
        });
    }

    private _renderLogin(): TemplateResult {
        return html`<div class="center">
            <img src=${BRAND_LOGO_PATH} alt="" />
            <h1>${this._text('login_title')}</h1>
            ${this._sessionExpired
                ? html`<p class="sub session-expired" data-canon="session-expired">${this._text('session_expired')}</p>`
                : html`<p class="sub">${this._text('login_subtitle')}</p>`}
            <button class="cta" ?disabled=${this._loginBusy} @click=${() => void this._login()}>
                ${this._loginBusy ? this._text('login_waiting') : this._text('login_cta')}
            </button>
        </div>
        <div class="themecorner">${this._renderThemeToggle()}</div>`;
    }

    private _renderError(): TemplateResult {
        return html`<div class="center">
            <p class="error">${this._fatal}</p>
            <button class="cta" @click=${() => void this._bootstrap()}>${this._text('error_retry')}</button>
        </div>`;
    }

    private _renderCreate(): TemplateResult {
        const credentials = this._credentials;
        if (!credentials) throw new Error('companion: profile required');
        return html`<div class="assistant-editor">
            <flow-ui-assistant-create locale=${this._locale}
                .createAssistant=${async (payload: AssistantCreateRequest) => {
                    const agent = await createCompanyAssistant(credentials.host, credentials.account.api_key, payload);
                    if (credentials !== this._credentials) return null;
                    this._agents = [agent, ...this._agents];
                    this._agentFilter = '';
                    return agent.flow_id;
                }}
                @assistant-cancel=${() => { this._phase = 'picker'; }}
                @assistant-created=${(event: CustomEvent<string>) => this._openAgent(event.detail)}
            ></flow-ui-assistant-create>
        </div>`;
    }

    private async _connectClient(client: McpClient): Promise<void> {
        if (this._connecting !== null) return;
        const session = this._credentials;
        this._connecting = client;
        this._notice = null;
        try {
            const next = await desktopIpc.connectMcp(client);
            if (session === this._credentials) {
                const role = next === 'ClaudeLogin' || next === 'OpenCodeLogin' ? 'alert' : 'status';
                this._notice = { role, text: this._text(MCP_NEXT[next], { client }) };
            }
        } catch {
            if (session === this._credentials) this._notice = { role: 'alert', text: this._text('mcp_failed', { client }) };
        } finally {
            if (session === this._credentials) this._connecting = null;
        }
    }

    private _renderIntegrations() {
        const connections = renderConnections({
            clients: this._mcpClients,
            connecting: this._connecting,
            text: (key, vars) => this._text(key, vars),
            connect: client => void this._connectClient(client),
            manage: () => void this._act(() => desktopIpc.manageMcp()),
        });
        return html`<div class="integrations" slot="account">
            ${this._mcpClients.length ? html`<details>
                <summary>${this._text('mcp_other')}</summary>
                ${connections}
            </details>` : connections}
        </div>`;
    }

    private _renderPicker(): TemplateResult {
        const credentials = this._credentials;
        if (credentials === null) throw new Error('companion: picker requires a session');
        const query = this._agentFilter.trim().toLowerCase();
        const visible = query === ''
            ? this._agents
            : this._agents.filter((agent) => agent.name.toLowerCase().includes(query)
                || (agent.description !== null && agent.description.toLowerCase().includes(query)));
        return html`<div class="picker" @keydown=${this._pickerKeys}>
            <div class="pickerhead">
                ${this._activeFlowId ? html`<button class="back" @click=${() => this._openAgent(this._activeFlowId)}>
                    ${flowUIGlyph('chevron-left')}${flowUIText(this._locale, 'sessions_resume')}
                </button>` : nothing}
                <div class="pickerrow">
                    <h1 class="pickertitle">${this._text('picker_title')}</h1>
                    <platform-button variant="secondary" density="compact" data-action="new-assistant"
                        @click=${() => { this._phase = 'create'; }}>
                        ${flowUIGlyph('plus', 16)}${flowUIText(this._locale, 'assistant_new')}
                    </platform-button>
                </div>
                <platform-field class="search" mode="edit" input-type="search" pill-density="compact"
                    .placeholder=${this._text('picker_search')} .value=${this._agentFilter}
                    @change=${(event: CustomEvent<{ value: string }>) => { this._agentFilter = event.detail.value; }}
                ><span slot="prefix">${flowUIGlyph('search')}</span></platform-field>
            </div>
            <div class="cards">
                ${visible.length === 0
                    ? html`<div class="empty" role="status">${this._agents.length === 0 ? this._text('picker_empty') : this._text('picker_not_found')}</div>`
                    : nothing}
                ${visible.map((agent) => html`
                    <button class="agent" aria-current=${agent.flow_id === this._activeFlowId ? 'true' : nothing}
                        @click=${() => this._openAgent(agent.flow_id)}>
                        <span class="avatar" aria-hidden="true">${agent.store_card_image_url === null
                            ? agent.name.slice(0, 1).toUpperCase()
                            : html`<img src=${flowUIMediaSrc(credentials.host, agent.store_card_image_url)} alt="" />`}</span>
                        <span class="meta">
                            <div class="name">${agent.name}</div>
                            ${agent.description === null ? nothing : html`<div class="desc">${agent.description}</div>`}
                        </span>
                        ${flowUIGlyph(agent.flow_id === this._activeFlowId ? 'check' : 'chevron-right', 18)}
                    </button>`)}
            </div>
            ${this._renderIntegrations()}
        </div>`;
    }

    private _renderChat(): TemplateResult {
        const credentials = this._credentials;
        if (credentials === null) throw new Error('companion: chat requires a session');
        const workspace = this._workspace;
        const agentName = this._agents.find(item => item.flow_id === this._activeFlowId)?.name ?? this._activeFlowId;
        const switchLabel = `${this._text('chat_agents_button')} · ${agentName}`;
        return html`
            <flow-ui-workspace ?inert=${this._phase !== 'chat'} user-id=${credentials.account.user_id} locale=${this._locale}
                .workspace=${{
                    folder: workspace === null ? null : workspace.workspace_folder,
                    branch: workspace === null ? null : workspace.git_branch,
                    pick: () => this._loadWorkspace(this._projectId, true),
                    repository: workspace?.has_git
                        ? (action: RepositoryAction) => this._repository(workspace, action) : undefined,
                    access: {
                        revoke: workspace ? () => this._revokeWorkspace(workspace) : undefined,
                        title: this._text('mode_title'),
                        options: (['ask', 'auto_edit', 'allow_all'] as const).map(mode => ({
                            label: this._text(`mode_${mode}_badge`),
                            hint: this._text(`mode_${mode}_hint`),
                            active: mode === this._permissionMode,
                            select: () => this._setPermissionMode(mode),
                        })),
                    },
                }}
                @flow-ui-project-change=${(event: CustomEvent<{ projectId?: string | null }>) => this._loadWorkspace(event.detail.projectId)}
                @flow-ui-session-select=${(event: CustomEvent<ChatSession>) => {
                    const item = event.detail;
                    this._activeFlowId = item.flow_id;
                    this._branchId = item.branch_id;
                    this._contextId = item.context_id;
                    this._rememberAgent();
                }}>
                <div class="bar" slot="toolbar">
                    <button class="chip agent-switch" aria-label=${switchLabel} title=${switchLabel}
                        @click=${(event: Event) => leaveChatWorkspace(event, () => { this._phase = 'picker'; })}>
                        <span>${agentName}</span>${flowUIGlyph('chevron-down', 15)}
                    </button>
                </div>
                ${this._phase === 'chat' ? this._renderIntegrations() : nothing}
                <div class="account" slot="account">
                    <img src=${BRAND_LOGO_PATH} alt="">
                    <div><span title=${credentials.account.user_name}>${credentials.account.user_name}</span>
                        <span title=${credentials.account.company_name}>${credentials.account.company_name}</span></div>
                    ${this._renderThemeToggle()}
                    <button class="chip logout" title=${this._text('logout')} aria-label=${this._text('logout')}
                        @click=${(event: Event) => leaveChatWorkspace(event, () => void this._logout())}>${flowUIGlyph('logout', 18)}</button>
                </div>
                <platform-flow-ui
                    flow-id=${this._activeFlowId}
                    branch-id=${this._branchId}
                    base-url="${credentials.host}/flows"
                    credentials="omit"
                    display="page"
                    theme="auto"
                    locale=${this._locale}
                    platform-ui-origin=${companyWebOrigin(credentials.host, credentials.account.company_subdomain)}
                    context-id=${this._contextId}
                    company-id=${credentials.account.company_id}
                    user-id=${credentials.account.user_id}
                    model-picker
                    .getRequestHeaders=${() => ({ Authorization: `Bearer ${credentials.account.api_key}` })}
                    .getExtraMetadataVariables=${() => this._flowVariables()}
                    .clientToolsHandler=${this._clientTools}
                    @flow-ui-ready=${this._onChatReady}
                    @flow-ui-open-observability=${this._onOpenObservability}
                ></platform-flow-ui>
            </flow-ui-workspace>`;
    }

    protected override updated(changed: PropertyValues) {
        super.updated(changed);
        if (changed.has('_phase') && this._approvals.length === 0) {
            if (this._phase === 'picker' && !matchMedia('(pointer: coarse)').matches) {
                const field = this.renderRoot.querySelector<PlatformElement>('platform-field.search');
                if (field) void field.updateComplete.then(() => {
                    if (field.isConnected && field.shadowRoot) deepFindFocusable(field.shadowRoot)?.focus();
                });
            } else if (this._phase === 'chat' && changed.get('_phase') === 'picker') {
                this.renderRoot.querySelector<HTMLElement>('.agent-switch')?.focus({ preventScroll: true });
            }
        }
        if (!changed.has('_approvals')) return;
        const previous = changed.get('_approvals') as ApprovalRequest[] | undefined;
        const dialog = this.renderRoot.querySelector<HTMLDialogElement>('dialog.approval');
        if (!dialog || previous?.[0] === this._approvals[0]) return;
        if (!dialog.open) dialog.showModal();
        dialog.scrollTop = 0;
        dialog.querySelector<HTMLButtonElement>('.deny')?.focus({ preventScroll: true });
    }

    private _renderApproval() {
        const request = this._approvals[0];
        if (request === undefined) return nothing;
        const agent = this._agents.find(item => item.flow_id === request.origin?.flow_id);
        const chat = this.renderRoot.querySelector('platform-flow-ui');
        const origin = request.origin;
        const matches = () => chat instanceof PlatformFlowUI && chat.isConnected && origin
            && origin.flow_id === chat.flowId && origin.session_id === `${chat.flowId}:${chat.contextId}`
            && origin.task_id === chat.store.activeTaskId && chat.store.executingDevice
            && chat.capabilities.cancel === true && !chat.effectiveReadonly;
        const stop = matches() ? () => {
            if (chat instanceof PlatformFlowUI && matches()) chat.requestTaskCancellation();
        } : undefined;
        return renderLocalApproval(request, this._locale, agent?.name,
            decision => void this._resolveApproval(request, decision), stop);
    }

    override render(): TemplateResult {
        return html`
            ${this._installedVersion !== '' ? html`<div class="banner update">
                <span>${this._text('update_ready', { version: this._installedVersion })}</span>
                <button class="chip" @click=${() => void this._act(() => desktopIpc.restartApp())}>${this._text('update_restart')}</button>
            </div>` : nothing}
            ${this._permissionMode === 'allow_all' ? html`<button class="banner mode" title=${this._text('mode_reset')}
                @click=${() => void this._setPermissionMode('ask')}><span>${this._text('mode_allow_all_badge')}</span></button>` : nothing}
            ${this._notice !== null ? html`<div class="banner notice" role=${this._notice.role}>
                <span>${this._notice.text}</span>
                <button class="chip" @click=${() => { this._notice = null; }}>${this._text('notice_dismiss')}</button>
            </div>` : nothing}
            <div class="body">
                ${this._phase === 'loading' ? html`<div class="center"><p class="sub">${this._text('loading')}</p></div>` : nothing}
                ${this._phase === 'error' ? this._renderError() : nothing}
                ${this._phase === 'login' ? this._renderLogin() : nothing}
                ${this._phase === 'create' ? this._renderCreate() : nothing}
                ${this._phase === 'picker' ? this._renderPicker() : nothing}
                ${this._activeFlowId && (this._phase === 'chat' || this._phase === 'picker' || this._phase === 'create')
                    ? this._renderChat() : nothing}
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
