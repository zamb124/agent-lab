/**
 * Окно Linnex Desktop: вход → выбор агента → чат. Данные — только Rust IPC (`tauri-desktop-bridge`),
 * чат — штатный `<platform-flow-ui>` с пикером модели и исполнителем локальных инструментов.
 * Волны сессий веб-платформы Rust исполняет фоном; окно показывает их карточки подтверждения.
 */

import '@platform/lib/components/fields/platform-field.js';
import { rowMeta } from '@platform/lib/styles/shared/records.styles.js';
import { css, html, nothing, type PropertyDeclarations, type TemplateResult } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import '@platform/lib/components/flow-ui-workspace.js';
import type { ChatSession } from '@platform/lib/flow-ui/runtime/session-page.js';
import { flowUIGlyph } from '@platform/lib/flow-ui/utils/glyph.js';
import { BRAND_LOGO_PATH } from '@platform/lib/flow-ui/shell/brand-logo.js';
import type { ClientToolsHandler, ClientToolsInterruptWire } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';
import { resolveInitialUiLocale } from '@platform/lib/utils/i18n-initial-locale.js';
import { storageGet, storageGetJson, storageRemove, storageSet, storageSetJson } from '@platform/lib/utils/platform-storage.js';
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
    type PermissionMode,
    type WorkspaceInfo,
} from '@platform/lib/utils/tauri-desktop-bridge.js';
import desktopEn from '../../../../core/i18n/translations/en/desktop.json' with { type: 'json' };
import desktopRu from '../../../../core/i18n/translations/ru/desktop.json' with { type: 'json' };

type DesktopTextKey = keyof typeof desktopRu;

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

const AGENT_STORAGE_KEY = platformStorageKey('frontend', 'companion.agent');
const THEME_STORAGE_KEY = platformStorageKey('frontend', 'companion.theme');
/** Ручной выбор темы окна; отсутствие ключа — следовать системе. */
type ThemeMode = 'system' | 'light' | 'dark';
/** Lara — ассистент платформы по умолчанию, пока пользователь не выбрал другого агента. */
const DEFAULT_AGENT_ID = 'lara';

/** Контексты диалогов durable per (пользователь, агент): перезагрузка окна продолжает тот же разговор.
 *  Пары «user/flow» живут внутри JSON-карты: схема ключа platformStorageKey не допускает дефисы слагов. */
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

type ShellPhase = 'loading' | 'error' | 'login' | 'picker' | 'chat';

function errorText(error: unknown): string {
    return desktopErrorText(error);
}

export class CompanionShell extends PlatformElement {
    static override properties: PropertyDeclarations = {
        _phase: { state: true },
        _fatal: { state: true },
        _notice: { state: true },
        _sessionExpired: { state: true },
        _loginBusy: { state: true },
        _credentials: { state: true },
        _agents: { state: true },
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
    declare private _notice: string;
    declare private _sessionExpired: boolean;
    declare private _loginBusy: boolean;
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
    private _branchId = 'default';
    private _projectId: string | null | undefined;
    private _clientTools: ClientToolsHandler | null = null;
    private readonly _unlisten: (() => void)[] = [];
    private readonly _lightScheme = window.matchMedia('(prefers-color-scheme: light)');

    constructor() {
        super();
        this._phase = 'loading';
        this._fatal = '';
        this._notice = '';
        this._loginBusy = false;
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
        .bar, .account, .bar .agent-switch {
            display: flex; align-items: center; gap: var(--space-2); min-width: 0;
        }
        .bar { padding: var(--space-2) var(--space-3); }
        .bar .agent-switch { margin-inline-end: auto; font-size: var(--text-base); font-weight: var(--font-semibold); }
        .bar .agent-switch span, .account span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .bar img { filter: var(--flow-ui-glyph-filter); }
        .bar button.chip {
            background: transparent; border: none; border-radius: var(--radius-md);
            padding: var(--space-2); width: auto; height: auto;
        }
        .bar button.chip:hover { background: var(--bg-tertiary); }
        .account { padding: var(--space-3) var(--space-2) 0; border-top: 1px solid var(--border-subtle); }
        .account img { width: 28px; height: 28px; border-radius: var(--radius-full); background: var(--flow-ui-logo-disc-bg); }
        .account div { min-width: 0; }
        .account span { display: block; font-size: var(--text-sm); font-weight: var(--font-medium); }
        .account span + span { font-size: var(--text-xs); color: var(--text-secondary); }
        @media (max-width: 600px) {
            .bar { padding-inline: var(--space-1); gap: 0; }
            .bar button.chip { min-height: 44px; }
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
        .banner.notice { background: var(--error-bg); color: var(--error); }
        .banner.update { background: var(--accent-subtle); }
        .body { position: relative; flex: 1; min-height: 0; display: flex; flex-direction: column; }
        .center {
            flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
            gap: var(--space-4); padding: var(--space-8); text-align: center;
        }
        .center img { width: 64px; height: 64px; }
        h1 { margin: 0; font-size: var(--text-2xl); font-weight: var(--font-semibold); }
        .sub { margin: 0; max-width: 340px; color: var(--text-secondary); font-size: var(--text-sm); line-height: 1.5; }
        .cta {
            border: none; border-radius: var(--radius-lg); padding: var(--space-3) var(--space-6);
            background: var(--accent); color: var(--text-on-accent); font-weight: var(--font-semibold); cursor: pointer;
        }
        .cta:hover:not(:disabled) { background: var(--accent-hover); }
        .cta:disabled { opacity: 0.6; cursor: default; }
        .error { color: var(--error); font-size: var(--text-sm); max-width: 420px; overflow-wrap: anywhere; }
        .pickerhead { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-4) var(--space-2); }
        .pickertitle { font-size: var(--text-lg); font-weight: var(--font-semibold); }
        .cards { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-2) var(--space-4) var(--space-4); overflow-y: auto; }
        .empty { padding: var(--space-6) var(--space-2); text-align: center; color: var(--text-tertiary); font-size: var(--text-sm); }
        .agent {
            display: flex; align-items: center; gap: var(--space-3); width: 100%; text-align: left; cursor: pointer;
            padding: var(--space-3); border-radius: var(--radius-lg);
            border: 1px solid var(--border-subtle); background: var(--bg-surface);
        }
        .agent:hover { border-color: var(--border-strong); background: var(--bg-elevated); }
        .avatar {
            flex: 0 0 auto; width: 40px; height: 40px; border-radius: var(--radius-md); overflow: hidden;
            display: flex; align-items: center; justify-content: center;
            background: var(--accent-subtle); color: var(--accent); font-weight: var(--font-semibold);
        }
        .avatar img { width: 100%; height: 100%; object-fit: cover; }
        .agent .meta { min-width: 0; }
        .agent .name { font-weight: var(--font-semibold); font-size: var(--text-sm); }
        .agent .desc { ${rowMeta} }
        .approval {
            position: fixed; inset: 0; z-index: 10; display: flex; align-items: center; justify-content: center;
            padding: var(--space-4); background: color-mix(in srgb, var(--bg-primary) 70%, transparent);
        }
        .card {
            width: 100%; max-width: 560px; max-height: 80vh; overflow-y: auto;
            padding: var(--space-5); border-radius: var(--radius-xl);
            border: 1px solid var(--border-default); background: var(--bg-elevated);
        }
        .card h3 { margin: 0 0 var(--space-2); font-size: var(--text-lg); }
        .card .tool { font-family: var(--font-mono); font-size: var(--text-sm); color: var(--text-secondary); }
        .card pre {
            margin: var(--space-3) 0 0; padding: var(--space-3); border-radius: var(--radius-md);
            background: var(--bg-secondary); font-family: var(--font-mono); font-size: var(--text-xs);
            white-space: pre-wrap; overflow-wrap: anywhere;
        }
        .row { display: flex; gap: var(--space-2); margin-top: var(--space-4); }
        .row button { flex: 1; border-radius: var(--radius-md); padding: var(--space-2); cursor: pointer; }
        .allow { border: none; background: var(--accent); color: var(--text-on-accent); font-weight: var(--font-semibold); }
        .deny { border: 1px solid var(--error-border); background: var(--error-bg); color: var(--error); }
        .always {
            width: 100%; margin-top: var(--space-2); padding: var(--space-2); cursor: pointer;
            border: 1px dashed var(--border-default); border-radius: var(--radius-md); background: none;
            color: var(--text-secondary); font-size: var(--text-xs);
        }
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
        document.documentElement.dataset.theme = override === 'system'
            ? this._lightScheme.matches ? 'light' : 'dark'
            : override;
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
                await desktopEvents.onApprovalExpired((toolCallId) => {
                    this._approvals = this._approvals.filter((request) => request.tool_call_id !== toolCallId);
                }),
                await desktopEvents.onPermissionMode((mode) => { this._permissionMode = mode; }),
                await desktopEvents.onUpdateInstalled((version) => { this._installedVersion = version; }),
                await desktopEvents.onSessionExpired(() => { this._expelToLogin(); }),
            );
            await desktopIpc.setTrayLabels(this._text('tray_open'), this._text('tray_quit'));
            this._clientTools = {
                deviceName: await desktopIpc.getDeviceName(),
                execute: (interrupt, projectId) => this._executeLocalTools(interrupt, projectId),
            };
        } catch (error) {
            this._fatal = errorText(error);
            this._phase = 'error';
            return;
        }
        await this._bootstrap();
    }

    /** Сессия, папка и агенты; ошибка показывается экраном с повтором. */
    private async _bootstrap() {
        this._phase = 'loading';
        try {
            this._permissionMode = await desktopIpc.getPermissionMode();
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
            this._fatal = errorText(error);
            this._phase = 'error';
        }
    }

    private async _enter() {
        this._workspace = null;
        this._projectId = undefined;
        const agents = await desktopIpc.listAgents();
        this._agents = agents
            .filter((agent) => !agent.hidden)
            .sort((left, right) => left.name.localeCompare(right.name, this._locale));
        const known = new Set(this._agents.map((agent) => agent.flow_id));
        const lastPick = storageGet(AGENT_STORAGE_KEY);
        if (lastPick !== null && known.has(lastPick)) this._openAgent(lastPick);
        else if (known.has(DEFAULT_AGENT_ID)) this._openAgent(DEFAULT_AGENT_ID);
        else this._phase = 'picker';
    }

    /** Ошибка действия пользователя — баннер над текущим экраном. */
    private async _act(action: () => Promise<void>) {
        this._notice = '';
        try {
            await action();
        } catch (error) {
            if (this._isSessionError(error)) {
                this._expelToLogin();
                return;
            }
            this._notice = errorText(error);
        }
    }

    /**
     * Сессия мертва (401 любой операции или проактивное событие фона) — единственная
     * реакция окна: повторный вход с объяснением. Контекст чата переживает вход —
     * contextId лежит в localStorage, история вернётся после логина.
     */
    private _expelToLogin(): void {
        this._sessionExpired = true;
        this._notice = '';
        this._loginBusy = false;
        this._phase = 'login';
    }

    /** kind отказа IPC — сессионный: операции бессмысленны до повторного входа. */
    private _isSessionError(error: unknown): boolean {
        const kind = desktopErrorKind(error);
        return kind === 'unauthorized' || kind === 'not_signed_in';
    }

    private async _login() {
        this._loginBusy = true;
        await this._act(async () => {
            this._credentials = await desktopIpc.login();
            this._sessionExpired = false;
            await this._enter();
        });
        this._loginBusy = false;
    }

    private async _logout() {
        await this._act(async () => {
            await desktopIpc.logout();
            this._credentials = null;
            this._sessionExpired = false;
            this._activeFlowId = '';
            this._agents = [];
            this._phase = 'login';
        });
    }

    private async _loadWorkspace(projectId: string | null | undefined, pick = false) {
        if (!pick) {
            this._projectId = projectId;
            this._workspace = null;
        }
        if (projectId === undefined) return;
        await this._act(async () => {
            const info = pick ? await desktopIpc.pickWorkspaceFolder(projectId) : await desktopIpc.getWorkspace(projectId);
            if (info && projectId === this._projectId) this._workspace = info;
        });
    }

    private _openAgent(flowId: string) {
        this._workspace = null;
        this._projectId = undefined;
        this._activeFlowId = flowId;
        this._contextId = this._persistedContextId();
        this._branchId = readContextMap()[`branch/${this._credentials?.account.user_id}/${flowId}`] ?? 'default';
        storageSet(AGENT_STORAGE_KEY, flowId);
        this._phase = 'chat';
    }

    /** Сохранённый контекст диалога активного агента; пустая строка — клиент создаст новый. */
    private _persistedContextId(): string {
        const credentials = this._credentials;
        if (credentials === null || this._activeFlowId === '') return '';
        return readContextMap()[`${credentials.account.user_id}/${this._activeFlowId}`] ?? '';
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
        map[`${credentials.account.user_id}/${this._activeFlowId}`] = contextId;
        map[`branch/${credentials.account.user_id}/${this._activeFlowId}`] = this._branchId;
        storageSetJson(CONTEXTS_STORAGE_KEY, map);
    }

    /** Паспорт рабочей папки — переменные хода: промпт знает ОС, shell и границу локальных инструментов. */
    private _flowVariables(): Record<string, unknown> | null {
        const workspace = this._workspace;
        if (workspace === null) return null;
        const variables: Record<string, unknown> = {
            workspace_folder: workspace.workspace_folder,
            os_platform: workspace.os_platform,
            default_shell: workspace.default_shell,
            workspace_has_agents_md: workspace.workspace_has_agents_md,
        };
        if (workspace.git_branch !== null) variables.git_branch = workspace.git_branch;
        return variables;
    }

    /** Волна открытого чата исполняется ядром; без папки инструменты вернут агенту ошибку сами. */
    private async _executeLocalTools(interrupt: ClientToolsInterruptWire, projectId: string | null) {
        const chat = this.renderRoot.querySelector('platform-flow-ui');
        if (!(chat instanceof PlatformFlowUI) || chat.contextId === '') throw new Error('companion: chat context is not open');
        return desktopIpc.executeLocalTools(this._activeFlowId, chat.contextId, interrupt.calls, projectId);
    }

    private async _resolveApproval(request: ApprovalRequest, decision: ApprovalDecision) {
        this._approvals = this._approvals.filter((pending) => pending !== request);
        await this._act(() => desktopIpc.resolveApproval(request.tool_call_id, decision));
    }

    private async _resetPermissionMode() {
        await this._act(async () => {
            await desktopIpc.setPermissionMode('ask');
            this._permissionMode = 'ask';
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

    private _renderPicker(): TemplateResult {
        const query = this._agentFilter.trim().toLowerCase();
        const visible = query === ''
            ? this._agents
            : this._agents.filter((agent) => agent.name.toLowerCase().includes(query)
                || (agent.description !== null && agent.description.toLowerCase().includes(query)));
        return html`
            <div class="pickerhead">
                <div class="pickertitle">${this._text('picker_title')}</div>
                <platform-field class="search" mode="edit" input-type="search" pill-density="compact"
                    .placeholder=${this._text('picker_search')} .value=${this._agentFilter}
                    @change=${(event: CustomEvent<{ value: string }>) => { this._agentFilter = event.detail.value; }}
                ></platform-field>
            </div>
            <div class="cards">
                ${visible.length === 0
                    ? html`<div class="empty">${this._agents.length === 0 ? this._text('picker_empty') : this._text('picker_not_found')}</div>`
                    : nothing}
                ${visible.map((agent) => html`
                    <button class="agent" @click=${() => this._openAgent(agent.flow_id)}>
                        <span class="avatar">${agent.store_card_image_url === null
                            ? agent.name.slice(0, 1).toUpperCase()
                            : html`<img src=${agent.store_card_image_url} alt="" />`}</span>
                        <span class="meta">
                            <div class="name">${agent.name}</div>
                            ${agent.description === null ? nothing : html`<div class="desc">${agent.description}</div>`}
                        </span>
                    </button>`)}
            </div>`;
    }

    private _renderChat(): TemplateResult {
        const credentials = this._credentials;
        if (credentials === null) throw new Error('companion: chat requires a session');
        const workspace = this._workspace;
        const agent = this._agents.find(item => item.flow_id === this._activeFlowId);
        return html`
            <flow-ui-workspace user-id=${credentials.account.user_id} locale=${this._locale}
                .workspace=${{
                    folder: workspace === null ? null : workspace.workspace_folder,
                    branch: workspace === null ? null : workspace.git_branch,
                    pick: () => this._loadWorkspace(this._projectId, true),
                }}
                @flow-ui-project-change=${(event: CustomEvent<{ projectId?: string | null }>) => this._loadWorkspace(event.detail.projectId)}
                @flow-ui-session-select=${(event: CustomEvent<ChatSession>) => {
                    const item = event.detail;
                    this._activeFlowId = item.flow_id;
                    this._branchId = item.branch_id;
                    this._contextId = item.context_id;
                    storageSet(AGENT_STORAGE_KEY, item.flow_id);
                }}>
                <div class="bar" slot="toolbar">
                    <button class="chip agent-switch" aria-label=${this._text('chat_agents_button')}
                        title=${this._text('chat_agents_button')} @click=${() => { this._phase = 'picker'; }}>
                        <span>${agent?.name ?? this._activeFlowId}</span>${flowUIGlyph('chevron-down', 15)}
                    </button>
                    ${this._renderThemeToggle()}
                    <button class="chip logout" title=${this._text('logout')} aria-label=${this._text('logout')}
                        @click=${() => void this._logout()}>${flowUIGlyph('logout', 18)}</button>
                </div>
                <div class="account" slot="account">
                    <img src=${BRAND_LOGO_PATH} alt="">
                    <div><span title=${credentials.account.user_name}>${credentials.account.user_name}</span>
                        <span title=${credentials.account.company_name}>${credentials.account.company_name}</span></div>
                </div>
                <platform-flow-ui
                    flow-id=${this._activeFlowId}
                    branch-id=${this._branchId}
                    base-url="${credentials.host}/flows"
                    credentials="omit"
                    display="page"
                    theme="auto"
                    locale=${this._locale}
                    platform-ui-origin=${credentials.host}
                    context-id=${this._contextId}
                    company-id=${credentials.account.company_id}
                    model-picker
                    .getRequestHeaders=${() => ({ Authorization: `Bearer ${credentials.account.api_key}` })}
                    .getExtraMetadataVariables=${() => this._flowVariables()}
                    .clientToolsHandler=${this._clientTools}
                    @flow-ui-ready=${this._onChatReady}
                ></platform-flow-ui>
            </flow-ui-workspace>`;
    }

    private _renderApproval(): TemplateResult | typeof nothing {
        const request = this._approvals[0];
        if (request === undefined) return nothing;
        const command = request.arguments.command;
        return html`<div class="approval"><div class="card">
            <h3>${this._text('approval_title')}</h3>
            <div class="tool">${request.name}</div>
            ${request.preview !== null
                ? html`<pre>${request.preview.unified_diff}</pre>`
                : typeof command === 'string'
                    ? html`<pre>${command}</pre>`
                    : html`<pre>${JSON.stringify(request.arguments, null, 2)}</pre>`}
            <div class="row">
                <button class="allow" @click=${() => void this._resolveApproval(request, 'approve')}>${this._text('approval_allow')}</button>
                <button class="deny" @click=${() => void this._resolveApproval(request, 'reject')}>${this._text('approval_deny')}</button>
            </div>
            <button class="always" title=${this._text('approval_always_hint')}
                @click=${() => void this._resolveApproval(request, 'approve_always')}>${this._text('approval_allow_always')}</button>
        </div></div>`;
    }

    override render(): TemplateResult {
        return html`
            ${this._installedVersion !== '' ? html`<div class="banner update">
                <span>${this._text('update_ready', { version: this._installedVersion })}</span>
                <button class="chip" @click=${() => void this._act(() => desktopIpc.restartApp())}>${this._text('update_restart')}</button>
            </div>` : nothing}
            ${this._permissionMode === 'allow_all' ? html`<button class="banner mode" title=${this._text('mode_allow_all_hint')}
                @click=${() => void this._resetPermissionMode()}><span>${this._text('mode_allow_all_badge')}</span></button>` : nothing}
            ${this._notice !== '' ? html`<div class="banner notice">
                <span>${this._notice}</span>
                <button class="chip" @click=${() => { this._notice = ''; }}>${this._text('notice_dismiss')}</button>
            </div>` : nothing}
            <div class="body">
                ${this._phase === 'loading' ? html`<div class="center"><p class="sub">${this._text('loading')}</p></div>` : nothing}
                ${this._phase === 'error' ? this._renderError() : nothing}
                ${this._phase === 'login' ? this._renderLogin() : nothing}
                ${this._phase === 'picker' ? this._renderPicker() : nothing}
                ${this._phase === 'chat' ? this._renderChat() : nothing}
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
