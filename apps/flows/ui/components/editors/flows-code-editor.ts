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

import type { Compartment as CodeMirrorCompartment, EditorState } from '@codemirror/state';
import type { EditorView as CodeMirrorEditorView } from '@codemirror/view';
import type { LSPClient as LspClient, Transport as LspTransport } from '@codemirror/lsp-client';
import { loadCodeMirrorChunk, type CodeMirrorModule } from '@platform/lib/codemirror/load.js';
import { randomUuid } from '@platform/lib/utils/uuid.js';
import { isFlowCodeLanguage } from '../../_helpers/flows-code-languages.js';
import { DebugSnapshot } from './flows-debug-inspector.js';
import type { DebugRun, DebugOutcome } from '../../_helpers/node-test-run-registry.js';
import type { DebugAction } from '@platform/lib/events/wire/flows.gen.js';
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
const debugControls = [
    {action: 'continue', icon: 'play', shortcut: 'F5'},
    {action: 'over', icon: 'step-over', shortcut: 'F10'},
    {action: 'into', icon: 'step-into', shortcut: 'F11'},
    {action: 'out', icon: 'step-out', shortcut: 'Shift+F11'},
    {action: 'stop', icon: 'stop', shortcut: 'Shift+F5'},
] as const satisfies readonly {action: DebugAction; icon: string; shortcut: string}[];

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
        debugScope: { type: String },
        _debugId: { state: true },
        _snapshot: { state: true },
        _seconds: { state: true },
        _outcome: { state: true },
        _points: { state: true },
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
        _lspStatus: { state: true },
    }
    declare debugScope: string;
    declare _debugId: string;
    declare _snapshot: DebugSnapshot | null;
    declare _points: number[];
    declare value: string;
    declare language: string;
    declare readonly: boolean;
    declare placeholder: string;
    declare showToolbar: boolean;
    declare headerOnly: boolean;
    declare disableLsp: boolean;
    declare _lspStatus: '' | 'lsp_failed' | 'lsp_retry' | 'lsp_access';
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
                overflow: hidden;
                display: flex;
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
                display: flex;
                flex-direction: column;
                height: 100%;
                max-height: 100%;
            }
            :host([fill-parent]) .cm-scroller {
                flex: 1 1 auto;
                min-height: 0;
                overflow: auto;
            }
            .debug-tools, .lsp-status { background: var(--island-panel-bg); }
            .debug-tools, .debug-controls, .debug-info, .debug-position, .debug-time, .debug-points {
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .debug-tools {
                flex: none;
                flex-wrap: wrap;
                row-gap: var(--space-1);
                padding: var(--space-1) var(--space-2);
                border-bottom: 1px solid var(--border-subtle);
                color: var(--text-secondary);
                font: var(--text-xs)/1.5 var(--font-sans);
                font-variant-numeric: tabular-nums;
            }
            .debug-controls { flex-wrap: wrap; gap: var(--space-1); }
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
            .debug-info { margin-inline-start: auto; }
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
            .debug-points { margin-inline-start: auto; }
            .debug-points platform-icon { color: var(--error); }
            .debug-message { flex: 1 1 0; min-width: 0; overflow-wrap: anywhere; }
            .debug-message[data-state="failed"], .debug-message[data-state="timeout"] { color: var(--error); }
            @container debugger (max-width: 28rem) {
                .debug-pause-label, .debug-time platform-icon { display: none; }
                .debug-time { padding-inline: var(--space-1) 0; }
                .debug-controls { gap: 0; }
                .debug-tools, .debug-info { column-gap: var(--space-1); }
            }
            @container debugger (max-width: 24rem) {
                .debug-position platform-icon { display: none; }
            }
            .debug-state {
                flex: 0 1 auto;
                min-width: 0;
                overflow: auto;
                max-height: min(36%, 14rem);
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
                padding: var(--space-2) var(--space-3);
                font: 600 var(--text-xs)/1.5 var(--font-sans);
                z-index: 1;
            }
            .debug-stack { font: var(--text-xs)/1.5 var(--font-mono); color: var(--text-secondary); margin-inline-start: var(--space-3); }
            #cm-wrap:has(.debug-state) { display: flex; flex-direction: column; }
            :host(:not([fill-parent], [fullscreen])) #cm-wrap:has(.debug-state) {
                block-size: clamp(20rem, 58dvh, 52rem);
            }
            #cm-wrap:has(.debug-state) #cm-host { flex: 1 1 auto; height: auto; min-height: 0; }
            @container debugger (min-width: 58rem) {
                #cm-wrap:has(.debug-state) { flex-direction: row; }
                .debug-state {
                    border-block-start: none;
                    border-inline-start: 1px solid var(--border-subtle);
                    max-height: 100%;
                    flex: 0 0 min(30%, 23rem);
                }
                .debug-state:not([open]) { flex: none; writing-mode: vertical-rl; }
                .debug-state:not([open]) .debug-stack { display: none; }
            }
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
            .lsp-status {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                padding: var(--space-2);
                font-size: var(--text-xs);
                color: var(--text-secondary);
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
                .editor-header-trailing { order: -1; }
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
                flex: 1 1 auto;
                min-height: 120px;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
                overflow: hidden;
            }
            #cm-host {
                height: 100%;
                min-height: 120px;
                min-width: 0;
                max-width: 100%;
                box-sizing: border-box;
                overflow: hidden;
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
    ];
    private _lspSessionOp: OpController;
    private readonly _fullscreen = new EditorFullscreenController(this, ensureFlowsCmTooltipMount,
        () => Boolean(this._editorView && this._cm?.dismissHover(this._editorView)));
    private readonly _editorTheme = new EditorThemeController(this, () => this._editorView);
    private _editorView: CodeMirrorEditorView | null;
    private _cm: CodeMirrorModule | null;
    private _readonlyCompartment: CodeMirrorCompartment | null;
    private _languageCompartment: CodeMirrorCompartment | null;
    private _wrappingCompartment: CodeMirrorCompartment | null;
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
        this._lspStatus = '';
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
        this._stopLsp();
        if (this._editorView) {
            this._editorView.destroy();
            this._editorView = null;
        }
        this._initInFlight = null;
        super.disconnectedCallback();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated?.(changed);
        if (changed.has('headerOnly')) {
            if (this.headerOnly) {
                this._endDebug();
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
        if (changed.has('value') || changed.has('language') || changed.has('debugScope')) {
            if (this._debugId) this._endDebug();
            this._outcome = '';
            if (this._points.length) this._points = [];
        }
        if ((changed.has('_points') || changed.has('_snapshot') || changed.has('debugScope')) && this._gutter) {
            if (changed.has('_snapshot')) this._cm.dismissHover(this._editorView);
            const doc = this._editorView.state.doc;
            const effects = [this._gutter.reconfigure(this._lineNumbers(this._editorView.state))];
            if (this._snapshot) effects.push(this._cm.revealDebugLine(doc, this._snapshot.pause.line));
            this._editorView.dispatch({ effects });
        }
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
        const host = this.renderRoot.querySelector('#cm-host');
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
        this._editorView = new cm.EditorView({
            state: cm.EditorState.create({
                doc: asString(this.value),
                extensions,
            }),
            parent: host,
        });
        if (this.debugScope) {
            this._editorView.dispatch({ effects: this._gutter.reconfigure(this._lineNumbers(this._editorView.state)) });
        }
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
        this._lspStatus = '';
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
            const reconnect = retry && attempt < 3;
            this._lspStatus = reconnect ? 'lsp_retry' : denied ? 'lsp_access' : 'lsp_failed';
            if (reconnect) this._scheduleLspRestart(attempt + 1);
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

    private _lineNumbers(state: EditorState) {
        const cm = this._cm;
        if (!cm) throw new Error('CodeMirror required');
        if (!this.debugScope) return cm.lineNumbers();
        return cm.debugGutter(state, this._points, this._snapshot?.pause.line ?? 0, line => {
            if (this._debugId) return;
            this._points = this._points.includes(line) ? this._points.filter(n => n !== line) : [...this._points, line];
        }, this._snapshot ?? undefined);
    }

    private _clearDebug() {
        window.clearTimeout(this._debugTimer);
        window.clearTimeout(this._clock);
        this._debugId = '';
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
        if (this._debugId) return;
        const session = {session_id: randomUuid(), breakpoints: this._points};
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
        if (!this._snapshot) return;
        const left = this._deadline - performance.now();
        this._seconds = Math.max(0, Math.ceil(left / 1000));
        if (left <= 0) {
            this._previous = this._snapshot = null;
            this._outcome = 'timeout';
            return;
        }
        this._clock = window.setTimeout(() => this._tick(), Math.min(1000, left));
    }

    private async _debugCommand(action?: DebugAction, delay = 80) {
        const session_id = this._debugId;
        if (!session_id || (action && !this._snapshot)) return;
        const pause_id = this._snapshot?.pause.pause_id;
        if (this._snapshot) this._previous = this._snapshot;
        this._snapshot = null;
        window.clearTimeout(this._clock);
        try {
            const status = await this._debugOp.run({session_id, pause_id, action});
            if (this._debugId !== session_id) return;
            if (!status) throw new Error('Debug control failed');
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
        const command = debugControls.find(control => control.shortcut === key);
        if (!command) return;
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat && (command.action === 'stop' || this._snapshot)) this._activateDebug(command.action);
    }

    private _debugButton({action, icon, shortcut}: typeof startControl | typeof debugControls[number]) {
        const label = this.t('code_editor.' + action);
        const disabled = action !== 'start' && action !== 'stop' && !this._snapshot;
        return html`
            <platform-help-hint dismiss-on-click placement="top" .summary=${shortcut ? label + ' · ' + shortcut : label}
                .details=${this.t('code_editor.' + action + '_hint')}>
                <platform-button toolbar icon-only density="compact" icon=${icon}
                    variant=${action === 'stop' ? 'ghost-danger' : 'ghost'}
                    aria-label=${label} aria-keyshortcuts=${shortcut || nothing}
                    data-debug=${action} ?disabled=${disabled}
                    @click=${() => this._activateDebug(action)}></platform-button>
            </platform-help-hint>`;
    }

    private _renderDebug() {
        const pause = this._snapshot?.pause;
        return html`
            <div class="debug-tools">
                <div class="debug-controls" role="group" aria-label=${this.t('code_editor.debug')}>
                    ${this._debugId ? debugControls.map(control => this._debugButton(control)) : this._debugButton(startControl)}
                </div>
                ${this._debugId ? html`
                    <div class="debug-info">
                        <span class="debug-position" role="status">
                            ${pause ? html`
                                <platform-icon name="pause" size="14" aria-hidden="true"></platform-icon>
                                <span class="debug-pause-label">${this.t('code_editor.paused')} ·</span>
                                <span>${this.t('code_editor.line')} ${pause.line}</span>
                            ` : this.t('code_editor.' + (this._outcome || (this._previous ? 'running' : 'starting')))}
                        </span>
                        ${pause ? html`
                            <span class="debug-time" role="timer" data-low=${this._seconds <= 15}
                                title=${this.t('code_editor.time_left')} aria-label=${this.t('code_editor.time_left')}>
                                <platform-icon name="clock" size="14" aria-hidden="true"></platform-icon>
                                ${Math.floor(this._seconds / 60)}:${String(this._seconds % 60).padStart(2, '0')}
                            </span>` : nothing}
                    </div>
                ` : html`
                    <span class="debug-message" role="status" data-state=${this._outcome}>
                        ${this.t('code_editor.' + (this._outcome || 'breakpoints'))}
                    </span>
                    ${this._points.length ? html`
                        <span class="debug-points" title=${this.t('code_editor.points')}>
                            <platform-icon name="breakpoint" size="12" aria-hidden="true"></platform-icon>
                            ${this._points.length}
                        </span>` : nothing}
                `}
            </div>
        `;
    }

    override render(): TemplateResult {
        return html`
            <div class="editor-root glass-subtle">
                ${this.showToolbar
                    ? html`
                        <div class="editor-header">
                            <slot name="toolbar-start"></slot>
                            ${this.headerOnly ? nothing : this._fullscreen.renderButton()}
                        </div>
                    `
                    : ''}
                ${this.debugScope ? this._renderDebug() : ''}
                ${this._lspStatus ? html`
                    <div class="lsp-status" role="status">
                        <span>${this.t('code_editor.' + this._lspStatus)}</span>
                        <platform-button toolbar density="compact" variant="secondary" @click=${() => this._restartLsp()}>
                            ${this.t('code_editor.reconnect')}
                        </platform-button>
                    </div>` : ''}
                ${this.headerOnly
                    ? ''
                    : html`
                <div id="cm-wrap">
                    <div id="cm-host"></div>
                    ${this._snapshot || this._previous ? html`
                        <details open class="debug-state">
                            <summary>
                                <span>${this.t('code_editor.locals')}</span>
                                <span class="debug-stack">${(this._snapshot ?? this._previous)?.pause.stack.join(' ← ')}</span>
                            </summary>
                            <flows-debug-inspector .snapshot=${this._snapshot}></flows-debug-inspector>
                        </details>` : nothing}
                </div>
                `}
            </div>
        `;
    }
}

customElements.define('flows-code-editor', FlowsCodeEditor);
