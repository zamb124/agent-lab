/**
 * flows-code-editor — обёртка над vendored CodeMirror.
 *
 * Lazy-импортирует `@platform/lib/codemirror/codemirror-lazy.js` при
 * первом mount. Поддерживает языки раннеров, `json` и `text`. Тема
 * переключается по `select(s => s.theme.mode)`.
 *
 * Свойства (API):
 *   - value: string
 *   - language: 'python' | 'javascript' | 'typescript' | 'go' | 'csharp' | 'json' | 'text'
 *   - readonly: boolean
 *   - placeholder: string (опц.)
 *   - showToolbar: boolean (шапка с переключателем полноэкранного режима)
 *   - headerOnly: boolean — только шапка (слот), без CodeMirror (для соседнего контента под шапкой)
 *   - lineWrapping: boolean — принудительно переносить длинные строки; для JSON включено автоматически.
 *   - slot `toolbar-start` — светлый DOM слева в шапке (вкладки «Код»/«Схема» и т.п.).
 *   - completionContext: object (опц.) — `{ parameters_schema }` для typed `args` stub LSP.
 *   - completionVariableKeys: string[] (опц.) — ключи `variables` / `state.variables` в stub LSP.
 *   - disableLsp: boolean (опц.) — не поднимать LSP-сессию (preview-поверхности).
 *   - insertAtCursor(text) — вставка в курсор/выделение или в начало до mount.
 *
 * События (emit, slot-композиция):
 *   - 'change' { value }
 *   - 'save' { value }    — Cmd/Ctrl+S
 * Tab в фокусе редактора вставляет четыре пробела (без ухода фокуса в форму).
 */

import type { ExecutionIssues } from '../../_helpers/node-test-run-registry.js';
import { sha256 } from '@noble/hashes/sha2.js';
import { bytesToHex } from '@noble/hashes/utils.js';
import type { CodePreview } from '@platform/lib/components/platform-draft-review.js';
import type { Compartment as CodeMirrorCompartment, EditorState } from '@codemirror/state';
import type { EditorView as CodeMirrorEditorView } from '@codemirror/view';
import type { LSPClient as LspClient, Transport as LspTransport } from '@codemirror/lsp-client';
import { loadCodeMirrorChunk, type CodeMirrorModule } from '@platform/lib/codemirror/load.js';
import { randomUuid } from '@platform/lib/utils/uuid.js';
import { isFlowCodeLanguage } from '../../_helpers/flows-code-languages.js';
import { ref } from 'lit/directives/ref.js';
import { live } from 'lit/directives/live.js';
import '@platform/lib/components/platform-resizable-split.js';
import { DebugPanelLayout } from './debug-panel-layout.js';
import { toolbarPopup, toolbarStyles, toolbarWidth } from '../common/code-toolbar.js';
import { type FlowsExceptionInspector, StackSelection } from './flows-exception-inspector.js';
import { DebugSnapshot } from './flows-debug-inspector.js';
import type { DebugRun, DebugOutcome } from '../../_helpers/node-test-run-registry.js';
import type { DebugAction, DebugException } from '@platform/lib/events/wire/flows.gen.js';
import { EditorFullscreenController, editorFullscreenStyles } from '@platform/lib/codemirror/editor-fullscreen.js';
import { EditorThemeController } from '@platform/lib/codemirror/editor-theme.js';
import type { OpController, ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-help-hint.js';
import { asString, isPlainObject } from '../../_helpers/flows-resolvers.js';
import { editorBodyPortalZIndex } from '@platform/lib/utils/modal-z-stack.js';
import { glassStyles } from '@platform/lib/styles/shared/glass.styles.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

const startControl = {action: 'start', icon: 'debug', shortcut: ''} as const;
const finish = {action: 'finish', icon: 'check', shortcut: 'F5'} as const;
const resume = {action: 'continue', icon: 'play', shortcut: 'F5'} as const;
const step = {action: 'over', icon: 'step-over', shortcut: 'F10'} as const;
const callSteps = [
    {action: 'into', icon: 'step-into', shortcut: 'F11'},
    {action: 'out', icon: 'step-out', shortcut: 'Shift+F11'},
] as const;
const stop = {action: 'stop', icon: 'stop', shortcut: 'Shift+F5'} as const;
const debugControls = [resume, step, ...callSteps, stop] as const satisfies readonly {action: DebugAction; icon: string; shortcut: string}[];

interface LspSession {
    wsPath: string;
    documentUri: string;
    rootUri: string;
    languageId: string;
}

function lspSession(value: Record<string, unknown>): LspSession {
    const wsPath = value.ws_path;
    const documentUri = value.document_uri;
    const rootUri = value.root_uri;
    const languageId = value.language_id;
    if (typeof wsPath !== 'string' || !wsPath.startsWith('/')) {
        throw new Error('code lsp ws_path required');
    }
    if (typeof documentUri !== 'string' || documentUri.length === 0) {
        throw new Error('code lsp document_uri required');
    }
    if (typeof rootUri !== 'string' || rootUri.length === 0) {
        throw new Error('code lsp root_uri required');
    }
    if (typeof languageId !== 'string' || languageId.length === 0) {
        throw new Error('code lsp language_id required');
    }
    return { wsPath, documentUri, rootUri, languageId };
}

const FLOWS_CM_TOOLTIP_MOUNT_ID = 'flows-cm-tooltip-mount';

/**
 * Единый контейнер на document.body для CM tooltips(): z-index инлайном (editorBodyPortalZIndex).
 * Внешний вид тултипов — селекторы `#flows-cm-tooltip-mount` в tokens.css (после инжекта baseTheme CM).
 *
 * @returns {HTMLElement}
 */
function ensureFlowsCmTooltipMount() {
    let el = document.getElementById(FLOWS_CM_TOOLTIP_MOUNT_ID);
    if (!el) {
        el = document.createElement('div');
        el.id = FLOWS_CM_TOOLTIP_MOUNT_ID;
        document.body.appendChild(el);
    }
    el.style.pointerEvents = 'none';
    el.style.zIndex = String(editorBodyPortalZIndex());
    return el;
}

export class FlowsCodeEditor extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        issues: { attribute: false },
        entrypoint: { type: String },
        breakOnException: { type: Boolean },
        _exception: { state: true },
        _finishing: { state: true },
        _selection: { state: true },
        _stackOpen: { state: true },
        _verified: { state: true },
        _reviewing: { state: true },
        debugScope: { type: String },
        _debugId: { state: true },
        _snapshot: { state: true },
        _seconds: { state: true },
        _outcome: { state: true },
        _points: { state: true },
        codePreview: { attribute: false },
        changedLines: { attribute: false },
        value: { type: String },
        language: { type: String },
        readonly: { type: Boolean },
        placeholder: { type: String },
        showToolbar: { type: Boolean, attribute: 'show-toolbar' },
        headerOnly: { type: Boolean, reflect: true, attribute: 'header-only' },
        fillParent: { type: Boolean, reflect: true, attribute: 'fill-parent' },
        fullscreen: { type: Boolean, reflect: true, attribute: 'fullscreen' },
        lineWrapping: { type: Boolean, reflect: true, attribute: 'line-wrapping' },
        completionContext: { type: Object, attribute: false },
        completionVariableKeys: { type: Array, attribute: false },
        disableLsp: { type: Boolean },
        _lspError: { state: true },
    }
    declare issues?: ExecutionIssues;
    declare entrypoint: string;
    declare breakOnException: boolean;
    declare _exception: DebugException | null;
    declare _finishing: boolean;
    declare _selection: StackSelection | null;
    declare _stackOpen: boolean;
    declare _verified: string | null;
    declare _reviewing: boolean;
    private _reviewView: CodeMirrorEditorView | null = null;
    private _reviewTheme?: EditorThemeController;
    declare debugScope: string;
    declare _debugId: string;
    declare _snapshot: DebugSnapshot | null;
    declare _points: number[];
    declare codePreview?: CodePreview;
    declare changedLines?: readonly number[];
    declare value: string;
    declare language: string;
    declare readonly: boolean;
    declare placeholder: string;
    declare showToolbar: boolean;
    declare headerOnly: boolean;
    declare disableLsp: boolean;
    declare _lspError: 'code_editor.lsp_failed' | 'code_editor.lsp_access' | null;
    declare fillParent: boolean;
    declare fullscreen: boolean;
    declare lineWrapping: boolean;
    declare completionContext: Record<string, unknown> | null;
    declare completionVariableKeys: string[];

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        glassStyles,
        css`
            :host {
                display: block;
                width: 100%;
                max-width: 100%;
                min-width: 0;
                min-height: 120px;
                box-sizing: border-box;
                font-family: var(--font-mono);
            }
            :host([header-only]) {
                min-height: 0;
            }
            :host([header-only]) .editor-root {
                min-height: 0;
            }
            :host([fullscreen]) #cm-wrap {
                flex: 1;
                min-height: 0;
            }
            :host([fullscreen]) #cm-host,
            :host([fullscreen]) .cm-editor,
            :host([fullscreen]) .cm-scroller {
                min-height: 0;
                height: 100%;
            }
            :host([fill-parent]) {
                min-height: 0;
                flex: 1 1 auto;
                display: flex;
                flex-direction: column;
                max-height: 100%;
            }
            :host([fill-parent]) .editor-root {
                flex: 1 1 auto;
                min-height: 0;
                display: flex;
                flex-direction: column;
                max-height: 100%;
            }
            :host([fill-parent]) #cm-wrap {
                flex: 1 1 auto;
                min-height: 0;
            }
            :host([fill-parent]) #cm-host {
                flex: 1 1 auto;
                min-height: 0;
                overflow: hidden;
                display: flex;
                flex-direction: column;
            }
            :host([fill-parent]) .cm-editor {
                min-height: 0;
                flex: 1 1 auto;
                flex-direction: column;
                height: 100%;
                max-height: 100%;
            }
            :host([fill-parent]) .cm-scroller {
                flex: 1 1 auto;
                min-height: 0;
                overflow: auto;
            }
            .debug-tools {
                flex: none;
                color: var(--text-secondary);
                font: var(--text-xs)/1.5 var(--font-sans);
                font-variant-numeric: tabular-nums;
            }
            .debug-controls, .debug-info, .debug-position, .debug-time, .debug-points {
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .debug-controls { flex: none; gap: var(--toolbar-action-gap); }
            .editor-header.debug-tools {
                flex-wrap: nowrap;
                white-space: nowrap;
                column-gap: var(--toolbar-action-gap);
            }
            .debug-controls .toolbar-options platform-button { justify-content: start; }
            .debug-tools.running .debug-controls .toolbar-options {
                min-width: min(15rem, 80vw);
            }
            .debug-controls:has(.toolbar-more) platform-help-hint:last-child::before { display: none; }
            .debug-controls platform-help-hint:last-child:not(:only-child)::before {
                content: '';
                align-self: center;
                block-size: var(--space-4);
                border-inline-start: 1px solid var(--border-strong);
                margin-inline: var(--space-1) var(--space-2);
            }
            .debug-controls platform-button {
                --text-secondary: var(--accent);
            }
            .debug-controls [data-debug="start"], .debug-controls [data-debug="continue"] {
                --text-secondary: var(--success);
                background: var(--success-bg);
            }
            .debug-controls [data-debug="stop"] { background: var(--error-bg); }
            .debug-info { flex: none; margin-inline-start: auto; }
            .debug-position {
                color: var(--accent);
                font-weight: 600;
            }
            .debug-time, .debug-points {
                gap: var(--space-1);
                padding-inline: var(--space-2);
                font-family: var(--font-mono);
            }
            .debug-time {
                border-inline-start: 1px solid var(--border-subtle);
                white-space: nowrap;
            }
            .debug-time[data-low=true] { color: var(--warning); }
            .debug-points platform-icon { color: var(--error); }
            .debug-message {
                min-width: 0;
                max-width: 25%;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .debug-message[data-state="failed"], .debug-message[data-state="timeout"] { color: var(--error); }
            .debug-tools .editor-header-trailing { margin-inline-start: 0; }
            .debug-tools.running:has(.debug-controls .debug-info) .editor-header-trailing { margin-inline-start: auto; }
            .debug-tools .editor-header-trailing::before {
                content: '';
                align-self: center;
                block-size: var(--space-4);
                border-inline-start: 1px solid var(--border-strong);
                margin-inline: var(--space-1);
            }
            .debug-tools:not(.running) .debug-controls { margin-inline-start: auto; }
            .debug-tools .toolbar-options .debug-info { margin: 0; justify-content: space-between; }
            @container debugger (max-width: 38rem) {
                .debug-pause-label, .debug-time platform-icon, .debug-position platform-icon { display: none; }
                .debug-time { padding-inline: var(--space-1) 0; }
                .debug-info { gap: var(--space-1); }
                .debug-controls platform-help-hint:last-child:not(:only-child)::before,
                .debug-tools .editor-header-trailing::before { display: none; }
                .debug-message, .debug-points {
                    position: absolute;
                    inline-size: 1px;
                    overflow: hidden;
                    clip-path: inset(50%);
                }
            }
            .debug-state {
                height: 100%;
                box-sizing: border-box;
                overflow: auto;
                background: var(--island-panel-bg);
                border-block-start: 1px solid var(--border-subtle);
                overflow-wrap: anywhere;
            }
            .debug-state summary {
                position: sticky;
                top: 0;
                cursor: pointer;
                color: var(--text-primary);
                background: var(--island-panel-bg);
                padding: var(--space-1) var(--space-2) var(--space-1) var(--space-3);
                font: 600 var(--text-xs)/1.5 var(--font-sans);
                white-space: nowrap;
                z-index: 1;
            }
            .debug-stack {
                font: var(--text-xs)/1.5 var(--font-mono);
                color: var(--text-secondary);
                margin-inline-start: var(--space-2);
                flex: 1;
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            #cm-wrap:not(:has(.debug-state))::part(side),
            #cm-wrap:has(details.debug-state:not([open]))::part(handle),
            details.debug-state:not([open]) [data-expand-panel] { display: none; }
            #cm-wrap:has(details.debug-state:not([open]))::part(side) { flex-basis: var(--control-min-tap-target); }
            :host(:not([fill-parent], [fullscreen])) #cm-wrap:has(.debug-state) {
                block-size: clamp(20rem, 58dvh, 52rem);
            }
            #cm-wrap:has(.debug-state) #cm-host { min-height: 0; }
            #cm-wrap[side="right"] .debug-state {
                border-block-start: none;
                border-inline-start: 1px solid var(--border-subtle);
            }
            #cm-wrap[side="right"] details.debug-state:not([open]) { writing-mode: vertical-rl; }
            #cm-wrap[side="right"] details.debug-state:not([open]) .debug-stack { display: none; }
            .cm-lara-removed {
                background: color-mix(in oklab, var(--error) 13%, transparent);
                box-shadow: inset 3px 0 var(--error);
                text-decoration: line-through;
                text-decoration-color: color-mix(in oklab, var(--error) 65%, transparent);
            }
            .cm-lara-addition {
                padding-inline: 4px;
                white-space: pre-wrap;
                overflow-wrap: anywhere;
                font: inherit;
                color: var(--text-primary);
                user-select: none;
            }
            .cm-lara-line, .cm-lara-addition {
                background: color-mix(in oklab, var(--success) 13%, transparent);
                box-shadow: inset 3px 0 var(--success);
            }
            .cm-exception-line { background: var(--error-bg); box-shadow: inset 3px 0 var(--error); }
            .cm-caller-line { background: var(--accent-subtle); box-shadow: inset 3px 0 var(--accent); }
            .cm-exception-line-range, .cm-caller-line-range {
                border-radius: var(--radius-2xs);
                background: color-mix(in oklab, var(--error) 14%, transparent);
                box-shadow: inset 0 -2px var(--error);
            }
            .cm-caller-line-range { background: var(--accent-subtle); box-shadow: inset 0 -2px var(--accent); }
            [data-show-stack] { flex: none; color: var(--error); background: var(--error-bg); }
            .cm-debug-line { background: var(--accent-subtle); box-shadow: inset 3px 0 var(--accent); }
            .cm-debug-symbol { background: var(--glass-tint-strong); text-decoration: underline var(--accent); }
            .cm-debug-hint {
                margin-inline-start: var(--space-4);
                font-size: var(--text-xs);
                color: var(--text-secondary);
                padding-inline: var(--space-1);
                border-radius: var(--radius-inset);
                user-select: none;
                pointer-events: none;
            }
            .cm-debug-changed { background: var(--success-bg); color: var(--success); }
            .lsp-action {
                position: absolute;
                inset-block-end: var(--space-3);
                inset-inline-end: var(--space-3);
                z-index: 3;
            }
            .lsp-action platform-button {
                background: var(--error-bg);
                box-shadow: var(--glass-shadow-medium);
            }
            .editor-header {
                container: code-toolbar / inline-size;
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-1);
                padding: var(--space-1);
                background: var(--island-panel-bg);
                border-bottom: 1px solid var(--border-subtle);
                overflow-x: auto;
                scrollbar-width: thin;
            }
            ::slotted(div[slot="toolbar-start"]) {
                display: contents;
            }
            .editor-header-trailing {
                margin-inline-start: auto;
                flex: none;
            }
            @media (max-width: 360px) {
                .editor-header { padding-inline: 0; }
            }
            @container code-toolbar (max-width: 450px) {
                ::slotted(flows-code-language-segment) { order: -2; }
            }
            .editor-root {
                container: debugger / inline-size;
                display: flex;
                flex-direction: column;
                min-height: 120px;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
                border-radius: var(--radius-md);
                overflow: hidden;
            }
            #cm-wrap {
                --split-grip: '';
                height: auto;
                flex: 1 1 auto;
                min-height: 120px;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
                overflow: hidden;
            }
            #cm-host {
                position: relative;
                height: 100%;
                min-height: 120px;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
                overflow: hidden;
            }
            #draft, #review { height: 100%; min-height: 0; }
            .editor-header.proposal {
                flex: none;
                overflow: visible;
                background: color-mix(in oklab, var(--accent) 5%, var(--island-panel-bg));
                border-bottom-color: color-mix(in oklab, var(--accent) 22%, var(--border-subtle));
            }
            :host(:not([fullscreen]):not([fill-parent])) .proposal ~ #cm-wrap .cm-scroller {
                max-height: min(52dvh, 40rem);
            }
            .editor-header.revision {
                flex-wrap: nowrap;
                background: var(--accent-subtle);
                color: var(--accent);
                padding-inline: var(--space-2);
                font-size: var(--text-xs);
                white-space: nowrap;
            }
            .revision span {
                overflow: hidden;
                text-overflow: ellipsis;
                margin-inline-end: auto;
            }
            .cm-editor {
                height: 100%;
                min-height: 120px;
                min-width: 0;
                max-width: 100%;
                width: 100%;
                box-sizing: border-box;
                font-size: var(--text-sm);
                background: transparent;
            }
            .cm-editor.cm-focused {
                outline: none;
            }
            .cm-content {
                padding: var(--space-2) var(--space-3);
                min-width: 0;
                overflow-wrap: anywhere;
            }
            .cm-scroller {
                min-width: 0;
                max-width: 100%;
                width: 100%;
                box-sizing: border-box;
                overflow: auto;
            }
            .cm-line {
                overflow-wrap: anywhere;
            }
        `,
        editorFullscreenStyles,
        toolbarStyles,
    ];
    private _lspSessionOp: OpController;
    private readonly _fullscreen = new EditorFullscreenController(this, ensureFlowsCmTooltipMount, () => {
        if (this._editorView && this._cm?.dismissHover(this._editorView)) return true;
        if (this._reviewing && this.matches(':focus-within')) {
            this._returnToDraft();
            return true;
        }
        if (!this._stackOpen || !this.renderRoot.querySelector('flows-exception-inspector:focus-within')) return false;
        this._closeStack();
        return true;
    });
    private readonly panel = new DebugPanelLayout(this);
    private readonly _editorTheme = new EditorThemeController(this, () => this._editorView);
    private _editorView: CodeMirrorEditorView | null;
    private _cm: CodeMirrorModule | null;
    private _readonlyCompartment: CodeMirrorCompartment | null;
    private _languageCompartment: CodeMirrorCompartment | null;
    private _wrappingCompartment: CodeMirrorCompartment | null;
    private _reviewLines: CodeMirrorCompartment | null = null;
    private _gutter: CodeMirrorCompartment | null = null;
    private readonly _debugOp: ControllerFor<'flows/code_debug'>;
    private _previous: DebugSnapshot | null = null;
    private _clock = 0;
    private _deadline = 0;
    declare _seconds: number;
    declare _outcome: DebugOutcome | 'stopped' | 'stale' | '';
    private _debugTimer = 0;
    private _lspCompartment: CodeMirrorCompartment | null;
    private _lspClient: LspClient | null;
    private _lspSocket: WebSocket | null;
    private _lspGeneration: number;
    private _lspRestartTimer: number;
    /** Fingerprint language + schema + variable_keys активной LSP-сессии; рестарт только при смене содержимого. */
    private _lspSessionFingerprint: string;
    private _initInFlight: Promise<void> | null;


    constructor() {
        super();
        this.debugScope = '';
        this.entrypoint = '';
        this.breakOnException = false;
        this._finishing = false;
        this._exception = null;
        this._reviewing = false;
        this._selection = null;
        this._verified = null;
        this._stackOpen = false;
        this._debugId = '';
        this._points = [];
        this._snapshot = null;
        this._seconds = 0;
        this._outcome = '';
        this._debugOp = this.useOp('flows/code_debug');
        this.value = '';
        this.language = 'text';
        this.readonly = false;
        this.placeholder = '';
        this.showToolbar = true;
        this.headerOnly = false;
        this.disableLsp = false;
        this._lspError = null;
        this.fillParent = false;
        this.fullscreen = false;
        this.lineWrapping = false;
        this.completionContext = null;
        this.completionVariableKeys = [];
        this._editorView = null;
        this._cm = null;
        this._readonlyCompartment = null;
        this._languageCompartment = null;
        this._wrappingCompartment = null;
        this._lspCompartment = null;
        this._lspSessionOp = this.useOp('flows/code_lsp_session');
        this._lspClient = null;
        this._lspSocket = null;
        this._lspGeneration = 0;
        this._lspRestartTimer = 0;
        this._lspSessionFingerprint = '';
        this._initInFlight = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent<KeyboardEvent>(this, 'keydown', event => this._debugShortcut(event));
        this.useDomEvent(document, 'visibilitychange', () => {
            if (!document.hidden && this._snapshot) {
                window.clearTimeout(this._clock);
                this._tick();
            }
        });
        this.updateComplete.then(() => {
            if (!this.isConnected || this.headerOnly) {
                return;
            }
            void this._ensureEditorMounted();
        });
    }

    override disconnectedCallback(): void {
        this._endDebug();
        this._destroyReview();
        this._stopLsp();
        if (this._editorView) {
            this._editorView.destroy();
            this._editorView = null;
        }
        this._initInFlight = null;
        super.disconnectedCallback();
    }

    private _closeStack() {
        this._stackOpen = false;
        this._returnToDraft();
    }

    private async _reopenStack() {
        this._stackOpen = true;
        await this.updateComplete;
        await this.renderRoot.querySelector<FlowsExceptionInspector>('flows-exception-inspector')?.focusSelection();
    }

    private _selectFrame(next: StackSelection | null) {
        const previous = this._selection;
        this._selection = next;
        this._stackOpen = Boolean(next);
        const target = next?.diagnostic?.source;
        const prior = previous?.diagnostic?.source;
        if (target && prior && previous?.issues === next?.issues && prior.revision === target.revision
            && prior.language === target.language && prior.entrypoint === target.entrypoint) return;
        this._reviewing = false;
        this._verified = null;
        if (!target || target.language !== this.language || (this.entrypoint && this.entrypoint !== target.entrypoint)) return;
        // Hash once per delivered report, including on HTTP development origins. Edits compare immutable text.
        const text = next?.issues.executedSource ?? this.value;
        const revision = 'sha256:' + bytesToHex(sha256(new TextEncoder().encode(text)));
        if (target.revision === revision) this._verified = text;
    }

    private get _showLocation() {
        return this._stackOpen && this._verified === this.value;
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate?.(changed);
        if (changed.has('_snapshot') && this._snapshot) this.panel.measure();
        if (this._reviewing && (this._verified === this.value || this.headerOnly || this.codePreview)) this._reviewing = false;
        if (changed.has('issues')) {
            const issues = this.issues;
            const failure = issues?.failures?.[0];
            const selected = this._selection;
            const delivered = selected && failure?.error.request_id && failure.error.request_id === selected.failure.error.request_id
                && failure.error.diagnostic?.source.revision === selected.diagnostic?.source.revision;
            if (delivered && issues) {
                this._selection = new StackSelection(issues, 0, selected.cause, selected.index);
            } else {
                this._selectFrame(issues?.failures?.length ? new StackSelection(issues) : null);
            }
        } else if (changed.has('debugScope') || changed.has('language') || changed.has('entrypoint')) {
            this._selectFrame(null);
        }
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated?.(changed);
        if (changed.has('headerOnly')) {
            if (this.headerOnly) {
                this._endDebug();
                this._destroyReview();
                this._stopLsp();
                if (this._editorView) {
                    this._editorView.destroy();
                    this._editorView = null;
                }
                this._initInFlight = null;
            } else if (!this._editorView && this.isConnected) {
                void this._ensureEditorMounted();
            }
        }
        if (this._editorView && (changed.has('fillParent') || changed.has('fullscreen'))) {
            queueMicrotask(() => {
                if (this._editorView) {
                    this._editorView.requestMeasure();
                }
            });
        }
        if (!this._editorView || !this._cm) {
            return;
        }
        if (changed.has('value')) {
            const current = this._editorView.state.doc.toString();
            if (current !== this.value) {
                this._editorView.dispatch({
                    changes: { from: 0, to: current.length, insert: asString(this.value) },
                });
            }
            if (this.fillParent) {
                queueMicrotask(() => {
                    if (this._editorView) {
                        this._editorView.requestMeasure();
                    }
                });
            }
        }
        if ((changed.has('codePreview') && changed.get('codePreview')?.rows !== this.codePreview?.rows)
            || changed.has('changedLines') || (this.changedLines?.length && changed.has('value'))) {
            this._markReviewedLines();
        } else if (changed.has('codePreview')) {
            this._revealChange();
        }
        if (changed.has('value') || changed.has('language') || changed.has('debugScope')) {
            if (this._debugId) this._endDebug();
            this._outcome = '';
            if (this._points.length) this._points = [];
        }
        const issueChanged = changed.has('_selection') || changed.has('_stackOpen') || changed.has('_verified')
            || (this._selection && changed.has('value') && (this._showLocation || changed.get('value') === this._verified));
        if ((changed.has('_points') || changed.has('_snapshot') || changed.has('debugScope') || issueChanged) && this._gutter) {
            if (changed.has('_snapshot')) this._cm.dismissHover(this._editorView);
            this._markLines(this._editorView);
        }
        if (changed.has('_reviewing') || issueChanged) this._syncReview();
        if ((changed.has('readonly') || changed.has('_debugId')) && this._readonlyCompartment) {
            this._editorView.dispatch({
                effects: this._readonlyCompartment.reconfigure(this._cm.EditorState.readOnly.of(this.readonly || Boolean(this._debugId))),
            });
        }
        if (changed.has('language') && this._languageCompartment) {
            this._editorView.dispatch({
                effects: this._languageCompartment.reconfigure(this._buildLanguageExtension()),
            });
        }
        if (
            changed.has('language')
            || changed.has('disableLsp')
            || changed.has('completionContext')
            || changed.has('completionVariableKeys')
        ) {
            this._maybeScheduleLspRestart();
        }
        if ((changed.has('language') || changed.has('lineWrapping')) && this._wrappingCompartment) {
            this._editorView.dispatch({
                effects: this._wrappingCompartment.reconfigure(this._buildWrappingExtension()),
            });
        }
    }

    async _ensureEditorMounted() {
        if (this.headerOnly) {
            return;
        }
        if (this._editorView) {
            return;
        }
        if (this._initInFlight) {
            return this._initInFlight;
        }
        const host = this.renderRoot.querySelector('#draft');
        if (!host) {
            queueMicrotask(() => {
                if (this.isConnected && !this._editorView) {
                    void this._ensureEditorMounted();
                }
            });
            return;
        }
        this._initInFlight = this._init(host).finally(() => {
            this._initInFlight = null;
        });
        void this._initInFlight.then(
            () => {
                if (this.isConnected && !this.headerOnly && !this._editorView) {
                    queueMicrotask(() => {
                        if (this.isConnected && !this._editorView) {
                            void this._ensureEditorMounted();
                        }
                    });
                }
            },
            () => {
                if (!this.isConnected || this.headerOnly || this._editorView) {
                    return;
                }
                window.setTimeout(() => {
                    if (this.isConnected && !this._editorView) {
                        void this._ensureEditorMounted();
                    }
                }, 200);
            },
        );
        return this._initInFlight;
    }

    async _init(host: Element) {
        if (!(host instanceof HTMLElement)) {
            throw new Error('flows-code-editor: host element required');
        }
        const cm = await loadCodeMirrorChunk();
        if (!this.isConnected || this._editorView || this.headerOnly) {
            return;
        }
        this._cm = cm;
        this._readonlyCompartment = new cm.Compartment();
        this._languageCompartment = new cm.Compartment();
        this._wrappingCompartment = new cm.Compartment();
        this._reviewLines = new cm.Compartment();
        this._gutter = new cm.Compartment();
        this._lspCompartment = new cm.Compartment();
        const fourSpaces = '    ';
        const keymapForTab = [
            {
                key: 'Tab',
                run: (view: CodeMirrorEditorView) => {
                    if (view.state.readOnly) {
                        return false;
                    }
                    view.dispatch(view.state.replaceSelection(fourSpaces));
                    return true;
                },
            },
            ...cm.defaultKeymap,
            ...cm.historyKeymap,
            {
                key: 'Mod-s',
                run: () => {
                    const editorView = this._editorView;
                    if (editorView === null) {
                        throw new Error('flows-code-editor: editor view required');
                    }
                    this.emit('save', { value: editorView.state.doc.toString() });
                    return true;
                },
            },
        ];
        const extensions = [
            cm.history(),
            this._reviewLines.of([]),
            this._gutter.of(cm.lineNumbers()),
            cm.tooltips({ parent: ensureFlowsCmTooltipMount(), position: 'absolute' }),
            this._readonlyCompartment.of(cm.EditorState.readOnly.of(this.readonly)),
            this._languageCompartment.of(this._buildLanguageExtension()),
            this._editorTheme.extension(cm),
            this._wrappingCompartment.of(this._buildWrappingExtension()),
            this._lspCompartment.of([]),
            cm.EditorState.tabSize.of(4),
            cm.keymap.of(keymapForTab),
            cm.EditorView.updateListener.of((update) => {
                if (update.docChanged) {
                    const next = update.state.doc.toString();
                    if (next !== this.value) {
                        this.value = next;
                        this.emit('change', { value: next });
                    }
                }
            }),
            cm.EditorView.theme({
                '&.cm-focused': { outline: 'none' },
                '.cm-line': { padding: '0 4px' },
            }),
        ];
        // The split's slot belongs to a different shadow tree. CodeMirror styles
        // and focus tracking must use the root that actually owns the document.
        this._editorView = new cm.EditorView({
            root: this.shadowRoot!,
            state: cm.EditorState.create({
                doc: asString(this.value),
                extensions,
            }),
            parent: host,
        });
        if (this.changedLines?.length || this.codePreview?.rows.length) this._markReviewedLines();
        if (this.debugScope || this._showLocation) this._markLines(this._editorView);
        if (this._reviewing) this._syncReview();
        const docText = asString(this.value);
        if (this._editorView.state.doc.toString() !== docText) {
            this._editorView.dispatch({
                changes: { from: 0, to: this._editorView.state.doc.length, insert: docText },
            });
        }
        if (this.fillParent) {
            queueMicrotask(() => {
                if (this._editorView) {
                    this._editorView.requestMeasure();
                }
            });
        }
        this._scheduleLspRestart();
    }

    _buildLanguageExtension() {
        return this._cm?.codeLanguage(this.language) ?? [];
    }

    _buildWrappingExtension() {
        if (!this._cm) {
            return [];
        }
        const lang = typeof this.language === 'string' ? this.language : '';
        if (this.lineWrapping || lang === 'json') {
            return this._cm.EditorView.lineWrapping;
        }
        return [];
    }

    _lspOptions() {
        const language = typeof this.language === 'string' && this.language.length > 0 ? this.language : 'text';
        const ctx = isPlainObject(this.completionContext) ? this.completionContext : {};
        const parametersSchema = isPlainObject(ctx.parameters_schema)
            ? ctx.parameters_schema
            : { type: 'object', properties: {} };
        const variableKeys = Array.isArray(this.completionVariableKeys)
            ? this.completionVariableKeys.filter((key) => typeof key === 'string' && key.length > 0)
            : [];
        return { language, parameters_schema: parametersSchema, variable_keys: variableKeys };
    }

    _maybeScheduleLspRestart() {
        if (this.disableLsp) {
            this._stopLsp();
            return;
        }
        if (JSON.stringify(this._lspOptions()) === this._lspSessionFingerprint) return;
        // An older request may resolve during debounce. Invalidate its generation
        // before scheduling the replacement workspace.
        if (this._lspSessionFingerprint) this._stopLsp();
        this._scheduleLspRestart();
    }

    _scheduleLspRestart(attempt = 0) {
        window.clearTimeout(this._lspRestartTimer);
        this._lspRestartTimer = window.setTimeout(() => {
            this._lspRestartTimer = 0;
            void this._restartLsp(attempt);
        }, attempt ? 1000 * 2 ** (attempt - 1) : 250);
    }

    _stopLsp() {
        window.clearTimeout(this._lspRestartTimer);
        this._lspRestartTimer = 0;
        this._lspError = null;
        this._lspGeneration += 1;
        this._lspSessionFingerprint = '';
        this._lspClient?.disconnect();
        this._lspClient = null;
        this._lspSocket?.close();
        this._lspSocket = null;
        if (this._editorView && this._lspCompartment) {
            this._editorView.dispatch({effects: this._lspCompartment.reconfigure([])});
        }
    }

    async _restartLsp(attempt = 0) {
        const view = this._editorView, cm = this._cm, compartment = this._lspCompartment;
        if (!view || !cm || !compartment || !this.isConnected) return;
        const options = this._lspOptions();
        const fingerprint = JSON.stringify(options);
        if (fingerprint === this._lspSessionFingerprint) return;
        this._stopLsp();
        if (this.disableLsp || !isFlowCodeLanguage(options.language)) return;
        this._lspSessionFingerprint = fingerprint;
        const generation = this._lspGeneration;
        const fail = (retry: boolean, denied = false) => {
            if (generation !== this._lspGeneration) return;
            this._stopLsp();
            if (retry && attempt < 3) {
                this._scheduleLspRestart(attempt + 1);
                return;
            }
            this._lspError = denied ? 'code_editor.lsp_access' : 'code_editor.lsp_failed';
            this.toast(this._lspError, { type: 'error' });
        };
        try {
            const session = await this._lspSessionOp.run({...options, source: view.state.doc.toString()});
            if (generation !== this._lspGeneration) return;
            if (!isPlainObject(session)) {
                const status = this._lspSessionOp.failureStatus;
                fail(!status || status >= 500 || status === 429, status === 401 || status === 403);
                return;
            }
            const lsp = lspSession(session);
            const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            const socket = new WebSocket(protocol + '//' + window.location.host + lsp.wsPath);
            this._lspSocket = socket;
            let readyAt = 0;
            socket.addEventListener('close', event => {
                // Rapid post-initialize disconnects count against the same retry budget.
                if (readyAt && performance.now() - readyAt >= 30000) attempt = 0;
                const denied = event.code === 1008 && event.reason !== 'session_expired';
                fail(!denied, denied);
            }, {once: true});
            await new Promise<void>(resolve => {
                const settled = () => {
                    socket.removeEventListener('open', settled);
                    socket.removeEventListener('close', settled);
                    window.clearTimeout(timer);
                    resolve();
                };
                const timer = window.setTimeout(() => { settled(); fail(true); }, 10000);
                socket.addEventListener('open', settled);
                socket.addEventListener('close', settled);
            });
            if (generation !== this._lspGeneration || socket.readyState !== WebSocket.OPEN) return;
            const listeners = new Map<(message: string) => void, (event: MessageEvent<string>) => void>();
            const transport: LspTransport = {
                send(message) {
                    if (socket.readyState === WebSocket.OPEN) socket.send(message);
                },
                subscribe(handler) {
                    const listener = (event: MessageEvent<string>) => handler(event.data);
                    listeners.set(handler, listener);
                    socket.addEventListener('message', listener);
                },
                unsubscribe(handler) {
                    const listener = listeners.get(handler);
                    if (listener) socket.removeEventListener('message', listener);
                    listeners.delete(handler);
                },
            };
            const client = cm.codeClient(lsp.rootUri, lsp.languageId, this.t('code_editor.overloads'));
            this._lspClient = client;
            client.connect(transport);
            await client.initializing;
            if (generation !== this._lspGeneration) return;
            view.dispatch({effects: compartment.reconfigure(client.plugin(lsp.documentUri, lsp.languageId))});
            readyAt = performance.now();
        } catch (error) {
            fail(true);
            if (!(error instanceof Error)) throw error;
        }
    }

    /** Формирует единый patch кода и схемы без изменения документа. */
    computeInsertionAtCursor(code: string): string {
        if (this._editorView) {
            const state = this._editorView.state;
            const doc = state.doc.toString();
            const selection = state.selection.main;
            const from = Math.min(selection.from, doc.length);
            const to = Math.min(selection.to, doc.length);
            return doc.slice(0, from) + code + doc.slice(to);
        }
        const current = typeof this.value === 'string' ? this.value : '';
        return current.length > 0 ? `${code}\n${current}` : code;
    }

    insertAtCursor(text: string): void {
        if (typeof text !== 'string' || text.length === 0) {
            throw new Error('flows-code-editor: insertAtCursor text required');
        }
        const view = this._editorView;
        if (view === null) {
            const current = asString(this.value);
            const separator = current.length > 0 ? '\n' : '';
            const next = `${text}${separator}${current}`;
            this.value = next;
            this.emit('change', { value: next });
            return;
        }
        view.dispatch(view.state.replaceSelection(text));
        view.focus();
    }

    private _returnToDraft() {
        this._reviewing = false;
        void this.updateComplete.then(() => this._editorView?.focus());
    }

    private _destroyReview() {
        this._reviewView?.destroy();
        this._reviewView = null;
    }

    private _syncReview() {
        const cm = this._cm;
        if (!this._reviewing || this._verified === null || !cm || !this._gutter) {
            this._destroyReview();
            return;
        }
        if (!this._reviewView) {
            const parent = this.renderRoot.querySelector('#review');
            if (!parent) return;
            // Keep the draft's history, cursor and LSP document mounted and untouched.
            this._reviewTheme ??= new EditorThemeController(this, () => this._reviewView);
            this._reviewView = new cm.EditorView({
                root: this.shadowRoot!, parent, doc: this._verified,
                extensions: [
                    cm.EditorState.readOnly.of(true), cm.EditorView.editable.of(false),
                    cm.EditorView.contentAttributes.of({'aria-label': this.t('code_editor.readonly_revision'), tabindex: '0'}),
                    cm.EditorState.tabSize.of(4), this._gutter.of(cm.lineNumbers()),
                    this._reviewTheme.extension(cm), this._buildLanguageExtension(), this._buildWrappingExtension(),
                ],
            });
            this.renderRoot.querySelector('flows-exception-inspector')?.scrollTo(0, 0);
            this._reviewView.focus();
        }
        this._markLines(this._reviewView);
    }

    private _markReviewedLines() {
        const view = this._editorView, cm = this._cm;
        if (!view || !cm || !this._reviewLines) return;
        const doc = view.state.doc;
        const applied = cm.Decoration.line({ class: 'cm-lara-line' });
        const removed = cm.Decoration.line({ class: 'cm-lara-removed' });
        const preview = this.codePreview?.rows ?? [];
        const ranges = preview.length ? [] : (this.changedLines ?? [])
            .filter(n => n > 0 && n <= doc.lines).map(n => applied.range(doc.line(n).from));
        // Block widgets are separate from the source, execution, clipboard and undo stack.
        class Addition extends cm.WidgetType {
            constructor(readonly text: string) { super(); }
            override toDOM() {
                const row = document.createElement('div');
                row.className = 'cm-lara-addition';
                row.textContent = this.text;
                return row;
            }
        }
        let line = 1;
        for (let i = 0; i < preview.length; i++) {
            const row = preview[i]!;
            if (row.kind === 'added') {
                const text = [row.text];
                while (preview[i + 1]?.kind === 'added') text.push(preview[++i]!.text);
                const end = line > doc.lines;
                const widget = new Addition(text.map(value => value || ' ').join('\n'));
                ranges.push(cm.Decoration.widget({ widget, block: true, side: end ? 1 : -1 })
                    .range(end ? doc.length : doc.line(line).from));
            } else {
                if (row.kind === 'removed' && line <= doc.lines) ranges.push(removed.range(doc.line(line).from));
                line++;
            }
        }
        const marks = cm.Decoration.set(ranges, true);
        const effects = [this._reviewLines.reconfigure([
            cm.EditorView.decorations.of(marks), preview.length ? cm.EditorView.lineWrapping : [],
        ])];
        if (!this.codePreview && ranges[0]) effects.push(cm.EditorView.scrollIntoView(ranges[0].from, { y: 'nearest' }));
        view.dispatch({ effects });
        this._revealChange();
    }

    private _revealChange() {
        const view = this._editorView, cm = this._cm;
        if (!view || !cm || !this.codePreview) return;
        const { doc } = view.state;
        const line = this.codePreview.line;
        // The text at the insertion position follows the widget. Anchor one line earlier
        // so even an insertion taller than the viewport starts in view.
        if (line === 1) view.scrollDOM.scrollTop = 0;
        else view.dispatch({ effects: cm.EditorView.scrollIntoView(doc.line(Math.min(doc.lines, line - 1)).from,
            { y: 'start', yMargin: 28 }) });
        this.renderRoot.querySelector('.editor-root')?.scrollIntoView({ block: 'nearest' });
    }

    private _markLines(view: CodeMirrorEditorView) {
        const cm = this._cm;
        if (!cm || !this._gutter) return;
        const trace = this._showLocation || view === this._reviewView ? this._selection : null;
        const effects = [this._gutter.reconfigure(this._lineNumbers(view.state, trace))];
        const selected = trace?.selected;
        const line = selected?.line ?? this._snapshot?.pause.line;
        const reveal = line && cm.revealDebugLine(view.state.doc, line, selected?.column);
        if (reveal) effects.push(reveal);
        view.dispatch({effects});
    }

    private _lineNumbers(state: EditorState, trace: StackSelection | null) {
        const cm = this._cm;
        if (!cm) throw new Error('CodeMirror required');
        if (!this.debugScope && !trace) return cm.lineNumbers();
        return cm.debugGutter(state, this._points, this._snapshot?.pause.line ?? 0, line => {
            if (!this.debugScope || this._debugId || this._reviewing) return;
            this._points = this._points.includes(line) ? this._points.filter(n => n !== line) : [...this._points, line];
        }, this._snapshot ?? undefined, trace?.origin, trace?.selected);
    }

    private _clearDebug() {
        window.clearTimeout(this._debugTimer);
        window.clearTimeout(this._clock);
        this._debugId = '';
        this._exception = null;
        this._finishing = false;
        this._previous = this._snapshot = null;
    }

    private _endDebug() {
        if (this._debugId) {
            void this._debugOp.run({session_id: this._debugId, action: 'stop'});
            this._outcome = 'stopped';
        }
        this._clearDebug();
    }

    private async _startDebug() {
        if (this._debugId || this._reviewing) return;
        this._selectFrame(null);
        const session = {session_id: randomUuid(), breakpoints: this._points, break_on_exception: this.breakOnException};
        const detail: DebugRun = {session};
        this._debugId = session.session_id;
        this._outcome = '';
        try {
            this.emit('debug-run', detail);
            if (!detail.execution) throw new Error('Missing node execution');
            this._debugTimer = window.setTimeout(() => void this._debugCommand(), 100);
            const outcome = await detail.execution;
            if (this._debugId === session.session_id) this._outcome = outcome || 'failed';
        } catch (error) {
            if (!(error instanceof Error)) throw error;
            if (this._debugId === session.session_id) this._outcome = 'failed';
        } finally {
            if (this._debugId === session.session_id) this._clearDebug();
        }
    }

    private _tick() {
        if (!this._snapshot && !this._exception) return;
        const left = this._deadline - performance.now();
        this._seconds = Math.max(0, Math.ceil(left / 1000));
        if (left <= 0) {
            if (this._exception) return;
            this._previous = this._snapshot = null;
            this._outcome = 'timeout';
            return;
        }
        this._clock = window.setTimeout(() => this._tick(), Math.min(1000, left));
    }

    private async _debugCommand(action?: DebugAction, delay = 80) {
        const session_id = this._debugId;
        if (!session_id || this._finishing || (action && !this._snapshot && !this._exception)) return;
        const pause_id = this._exception?.pause_id ?? this._snapshot?.pause.pause_id;
        this._finishing = action === 'finish';
        if (this._snapshot) this._previous = this._snapshot;
        this._snapshot = null;
        window.clearTimeout(this._clock);
        try {
            const status = await this._debugOp.run({session_id, pause_id, action});
            if (this._debugId !== session_id) return;
            if (!status) throw new Error('Debug control failed');
            if (this._finishing && !status.stale) return;
            this._finishing = false;
            this._exception = status.exception ?? null;
            if (status.exception) {
                this._previous = null;
                this._selectFrame(new StackSelection({failures: [{error: status.exception.error}]}));
                this._deadline = performance.now() + status.exception.remaining_ms;
                this._tick();
                return;
            }
            if (status.pause) {
                this._outcome = '';
                const pause = status.pause;
                this._snapshot = new DebugSnapshot(pause, this.language, this._previous, async cursor => {
                    const active = () => this._debugId === session_id && this._snapshot?.pause === pause;
                    if (!active()) return null;
                    const result = await this._debugOp.run({session_id, pause_id: pause.pause_id, cursor});
                    return active() ? result?.page ?? null : null;
                });
                this._previous = null;
                this._deadline = performance.now() + status.pause.remaining_ms;
                this._tick();
                return;
            }
            if (status.stale) this._outcome = 'stale';
            // The first check follows one Sandbox command cycle. Back off during builds and long runs.
            this._debugTimer = window.setTimeout(() => void this._debugCommand(undefined, Math.min(delay * 2, 800)), delay);
        } catch (error) {
            if (!(error instanceof Error)) throw error;
            if (this._debugId !== session_id) return;
            this._endDebug();
            this.toast('flows:code_editor.debug_error', { type: 'error' });
        }
    }

    private _activateDebug(action: DebugAction | 'start') {
        // Keep subsequent shortcuts in this editor when a command disappears or disables itself.
        this._editorView?.focus();
        if (action === 'start') void this._startDebug();
        else if (action === 'stop') this._endDebug();
        else void this._debugCommand(action);
    }

    private _debugShortcut(event: KeyboardEvent) {
        if (!this._debugId || event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
        const key = (event.shiftKey ? 'Shift+' : '') + event.key;
        const command = (this._exception ? [finish, stop] : debugControls).find(control => control.shortcut === key);
        if (!command) return;
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat && (command.action === 'stop' || this._snapshot || this._exception)) this._activateDebug(command.action);
    }

    private readonly toolbar = toolbarWidth(this, width =>
        width < 345 ? 'small' : width < 452 ? 'compact' : 'wide');

    private _debugButton({action, icon, shortcut}: typeof startControl | typeof finish | typeof debugControls[number], overflow = false) {
        const label = this.t('code_editor.' + action);
        const disabled = action !== 'start' && action !== 'stop' && (this._finishing || (!this._snapshot && !this._exception));
        if (overflow) {
            return html`
                <platform-button menu-item variant="ghost" aria-label=${label} aria-keyshortcuts=${shortcut}
                    data-debug=${action} ?disabled=${disabled} @click=${() => this._activateDebug(action)}>
                    <platform-icon name=${icon} size="18"></platform-icon>
                    ${label}
                    ${shortcut ? html`<kbd aria-hidden="true">${shortcut}</kbd>` : nothing}
                </platform-button>
            `;
        }
        const details = [this.t('code_editor.' + action + '_hint')];
        if (action === 'start') {
            if (this._outcome) details.unshift(this.t('code_editor.' + this._outcome));
            details.push(this._points.length
                ? this.t('code_editor.points') + ' · ' + this._points.length
                : this.t('code_editor.breakpoints'));
        }
        return html`
            <platform-help-hint dismiss-on-click hover-on-move placement="top" .summary=${shortcut ? label + ' · ' + shortcut : label}
                .details=${details.join(' ')}>
                <platform-button toolbar icon-only density="compact" icon=${icon}
                    variant=${action === 'stop' ? 'ghost-danger' : 'ghost'}
                    aria-label=${label} aria-keyshortcuts=${shortcut || nothing}
                    data-debug=${action} ?disabled=${disabled}
                    @click=${() => this._activateDebug(action)}></platform-button>
            </platform-help-hint>`;
    }

    private _debugInfo() {
        const pause = this._snapshot?.pause;
        const line = pause && this.t('code_editor.line') + ' ' + pause.line;
        return html`
            <div class="debug-info">
                <span class="debug-position" role="status" title=${line ?? nothing}>
                    ${this._exception ? html`
                        <platform-icon name="alert-circle" size="16" aria-label=${this.t('code_editor.runtime_error')}></platform-icon>
                        <span class="debug-pause-label">${this.t('code_editor.runtime_error')}</span>
                    ` : pause ? html`
                        <platform-icon name="pause" size="14" aria-hidden="true"></platform-icon>
                        <span class="debug-pause-label">${this.t('code_editor.paused')} ·</span>
                        <span>${this.toolbar.value === 'compact' ? '#' + pause.line : line}</span>
                    ` : this.t('code_editor.' + (this._outcome || (this._previous ? 'running' : 'starting')))}
                </span>
                ${pause || this._exception ? html`
                    <span class="debug-time" role="timer" data-low=${this._seconds <= 15}
                        title=${this.t('code_editor.time_left')} aria-label=${this.t('code_editor.time_left')}>
                        <platform-icon name="clock" size="14" aria-hidden="true"></platform-icon>
                        ${Math.floor(this._seconds / 60)}:${String(this._seconds % 60).padStart(2, '0')}
                    </span>` : nothing}
            </div>
        `;
    }

    private _debugControls() {
        const running = Boolean(this._debugId);
        const compact = this.toolbar.value !== 'wide';
        const small = this.toolbar.value === 'small';
        return html`
            <div class="debug-controls" role="group" aria-label=${this.t('code_editor.debug')}>
                ${this._exception ? html`
                    ${this._debugButton(finish)}
                    ${this._debugButton(stop)}
                    ${small ? this._debugInfo() : nothing}
                ` : running ? html`
                    ${this._debugButton(resume)}
                    ${this._debugButton(step)}
                    ${compact ? toolbarPopup(this, html`
                        ${small ? this._debugInfo() : nothing}
                        ${callSteps.map(control => this._debugButton(control, true))}
                    `) : callSteps.map(control => this._debugButton(control))}
                    ${this._debugButton(stop)}
                ` : this._debugButton(startControl)}
            </div>
            ${running && !small ? this._debugInfo() : nothing}
            ${!running && !this._selection && this._outcome ? html`
                <span class="debug-message" role="status" data-state=${this._outcome}
                    title=${this.t('code_editor.' + this._outcome)}>
                    ${this.t('code_editor.' + this._outcome)}
                </span>` : nothing}
            ${!running && this._points.length ? html`
                <span class="debug-points" title=${this.t('code_editor.points')}>
                    <platform-icon name="breakpoint" size="12" aria-hidden="true"></platform-icon>
                    ${this._points.length}
                </span>` : nothing}
        `;
    }

    private _renderToolbar() {
        if (this.codePreview) return html`<div class="editor-header proposal"><slot name="review"></slot></div>`;
        if (this._reviewing) return html`<div class="editor-header revision">
            <platform-icon name="lock" size="14"></platform-icon>
            <span role="status" title=${this.t('code_editor.readonly_revision')}>${this.t('code_editor.revision_title')}</span>
            <platform-button toolbar density="compact" variant="ghost" data-return-draft
                @click=${this._returnToDraft}>${this.t('code_editor.return_draft')}</platform-button>
            ${this.showToolbar ? this._fullscreen.renderButton(true) : nothing}
        </div>`;
        const debug = Boolean(this.debugScope) && !this.headerOnly;
        if (!this.showToolbar && !debug) return nothing;
        return html`
            <div class="editor-header ${debug ? 'debug-tools' : ''} ${this._debugId ? 'running' : ''}"
                ${debug ? ref(this.toolbar.observe) : nothing}>
                ${this.showToolbar && !this._debugId ? html`<slot name="toolbar-start"></slot>` : nothing}
                ${this._selection && !this._stackOpen ? html`
                    <platform-button toolbar icon-only variant="ghost" density="compact" icon="layers"
                        data-show-stack aria-label=${this.t('code_editor.call_stack')} title=${this.t('code_editor.call_stack')}
                        @click=${this._reopenStack}></platform-button>` : nothing}
                ${debug ? this._debugControls() : nothing}
                ${this.showToolbar && !this.headerOnly ? this._fullscreen.renderButton(true) : nothing}
            </div>
        `;
    }

    override render(): TemplateResult {
        const stack = this._selection && this._stackOpen;
        const locals = this._snapshot ?? this._previous;
        const split = this.panel;
        return html`
            <div class="editor-root glass-subtle">
                ${this._renderToolbar()}
                ${this.showToolbar && !this._debugId && !this._reviewing && !this.codePreview ? html`<slot name="toolbar-feedback"></slot>` : nothing}
                ${this.headerOnly
                    ? ''
                    : html`
                <platform-resizable-split id="cm-wrap" ${ref(split.observe)}
                    .side=${split.side} .size=${live(split.size)} .minSize=${split.min} .maxSize=${split.max}
                    .collapsed=${!stack && !locals} collapsed-size="0" @split-resize=${split.resize}>
                    <div id="cm-host">
                        ${this._reviewing ? html`<div id="review"></div>` : nothing}
                        <div id="draft" ?hidden=${this._reviewing}></div>
                        <span class="lsp-action">${this._lspError && !this._reviewing && !this.codePreview ? html`
                            <platform-help-hint dismiss-on-click placement="top"
                                .summary=${this.t('code_editor.reconnect')} .details=${this.t(this._lspError)}>
                                <platform-button toolbar icon-only variant="ghost-danger" density="compact"
                                    icon="refresh" data-lsp-reconnect aria-label=${this.t('code_editor.reconnect')}
                                    @click=${() => {
                                        this._editorView?.focus();
                                        void this._restartLsp();
                                    }}></platform-button>
                            </platform-help-hint>` : nothing}</span>
                    </div>
                    ${stack ? html`
                        <flows-exception-inspector slot="side" class="debug-state" .selection=${this._selection}
                            .current=${this._showLocation || this._reviewing}
                            .canReview=${this._verified !== null && !this._debugId}
                            .assistant=${Boolean(this.debugScope) && (!this._selection?.diagnostic || this._showLocation)}
                            @review-source=${() => { this._reviewing = true; }}
                            @select-frame=${(event: CustomEvent<StackSelection>) => this._selectFrame(event.detail)}
                            @close-stack=${this._closeStack}></flows-exception-inspector>` : locals ? html`
                        <details slot="side" open class="debug-state">
                            <summary>
                                <span>${this.t('code_editor.locals')}</span>
                                <span class="debug-stack">${locals.pause.stack.join(' ← ')}</span>
                                <platform-button toolbar icon-only variant="ghost" density="compact" data-expand-panel
                                    icon=${split.maximized ? 'collapse' : 'expand'} @click=${split.toggle}
                                    aria-label=${this.t(split.maximized ? 'code_editor.restore_panel' : 'code_editor.expand_panel')}>
                                </platform-button>
                            </summary>
                            <flows-debug-inspector .snapshot=${this._snapshot}></flows-debug-inspector>
                        </details>` : nothing}
                </platform-resizable-split>
                `}
            </div>
        `;
    }
}

customElements.define('flows-code-editor', FlowsCodeEditor);
