/**
 * platform-json-editor — компактный CodeMirror viewer/editor для JSON в платформенных UI.
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { EditorThemeController } from '../codemirror/editor-theme.js';
import type { CmCompartmentLike, CmEditorViewLike, CmModule } from '../codemirror/variable-extensions.js';
import { loadCodeMirror } from '../codemirror/load.js';
import './platform-icon.js';

export class PlatformJsonEditor extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        value: { type: String },
        readonly: { type: Boolean, reflect: true },
        showToolbar: { type: Boolean, attribute: 'show-toolbar' },
        fillParent: { type: Boolean, reflect: true, attribute: 'fill-parent' },
        fullscreen: { type: Boolean, reflect: true },
        minHeight: { type: Number, attribute: 'min-height' },
        validateJson: { type: Boolean, attribute: 'validate-json' },
        _invalid: { state: true },
        _error: { state: true },
    };
    declare value: string;
    declare readonly: boolean;
    declare showToolbar: boolean;
    declare fillParent: boolean;
    declare fullscreen: boolean;
    declare minHeight: number;
    declare validateJson: boolean;
    declare _invalid: boolean;
    declare _error: string;

    private _cm: CmModule | null;
    private _editorView: CmEditorViewLike | null;
    private _readonlyCompartment: CmCompartmentLike | null;
    private _initInFlight: Promise<void> | null;
    private readonly _editorTheme = new EditorThemeController(this, () => this._editorView);
    private _onWindowKeydown: (e: KeyboardEvent) => void;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: block;
                min-width: 0;
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
                overflow: hidden;
                background: var(--glass-solid-subtle);
            }
            :host([fullscreen]) {
                position: fixed;
                inset: var(--space-3);
                z-index: 10000;
                display: flex;
                flex-direction: column;
                background: var(--bg-primary);
                box-shadow: var(--glass-shadow-strong);
            }
            :host([fill-parent]) {
                display: flex;
                flex-direction: column;
                flex: 1;
                min-height: 0;
                height: 100%;
                border-radius: 0;
                border: 0;
                background: var(--bg-primary);
            }
            :host([fill-parent]) .editor-root {
                flex: 1;
                min-height: 0;
            }
            :host([fullscreen]) .editor-root {
                flex: 1 1 auto;
                min-height: 0;
            }
            .editor-root {
                display: flex;
                flex-direction: column;
                min-height: var(--json-editor-min-height, 220px);
            }
            .editor-toolbar {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border-bottom: 1px solid var(--glass-border-subtle);
                background: var(--glass-solid-medium);
            }
            .editor-title {
                color: var(--text-secondary);
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                text-transform: uppercase;
                letter-spacing: 0.04em;
            }
            .toolbar-actions {
                display: flex;
                align-items: center;
                gap: var(--space-1);
            }
            .icon-btn {
                width: 30px;
                height: 30px;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                color: var(--text-secondary);
                background: transparent;
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-sm);
                cursor: pointer;
            }
            .icon-btn:hover,
            .icon-btn:focus-visible {
                color: var(--text-primary);
                border-color: var(--accent);
                outline: none;
            }
            #cm-wrap {
                flex: 1 1 auto;
                min-height: 0;
                overflow: hidden;
            }
            #cm-host {
                height: 100%;
                min-height: 0;
                overflow: hidden;
            }
            .cm-editor {
                height: 100%;
                min-height: var(--json-editor-min-height, 220px);
                background: transparent;
                font-size: var(--text-sm);
            }
            .cm-editor.cm-focused {
                outline: none;
            }
            .cm-content {
                padding: var(--space-2) var(--space-3);
            }
            .cm-scroller {
                overflow: auto;
            }
            .cm-line {
                overflow-wrap: anywhere;
            }
            :host([data-invalid]) {
                border-color: var(--error);
            }
            .json-error {
                color: var(--error);
                font-size: var(--text-xs);
                padding: var(--space-1) var(--space-3) var(--space-2);
            }
        `,
    ];

    constructor() {
        super();
        this.value = '';
        this.readonly = true;
        this.showToolbar = true;
        this.fillParent = false;
        this.fullscreen = false;
        this.minHeight = 220;
        this.validateJson = false;
        this._invalid = false;
        this._error = '';
        this._cm = null;
        this._editorView = null;
        this._readonlyCompartment = null;
        this._initInFlight = null;
        this._onWindowKeydown = (e: KeyboardEvent) => {
            if (e.key === 'Escape' && this.fullscreen) {
                this.fullscreen = false;
            }
        };
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(window, 'keydown', this._onWindowKeydown, true);
        this.updateComplete.then(() => {
            if (this.isConnected) {
                void this._ensureEditorMounted();
            }
        });
    }

    override disconnectedCallback(): void {
        if (this._editorView) {
            this._editorView.destroy();
            this._editorView = null;
        }
        this._initInFlight = null;
        super.disconnectedCallback();
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated?.(changed);
        if (changed.has('minHeight')) {
            const value = Number.isFinite(this.minHeight) ? this.minHeight : 220;
            this.style.setProperty('--json-editor-min-height', `${value}px`);
        }
        if (!this._editorView || !this._cm) {
            return;
        }
        if (changed.has('value')) {
            const current = this._editorView.state.doc.toString();
            if (current !== this.value) {
                this._editorView.dispatch({
                    changes: { from: 0, to: current.length, insert: this.value },
                });
            }
        }
        if (changed.has('readonly') && this._readonlyCompartment) {
            this._editorView.dispatch({
                effects: this._readonlyCompartment.reconfigure(this._cm.EditorState.readOnly.of(this.readonly)),
            });
        }
    }

    _emitEditorChange(next: string): void {
        this.value = next;
        if (!this.validateJson) {
            this._invalid = false;
            this._error = '';
            this.removeAttribute('data-invalid');
            this.emit('change', { value: next });
            return;
        }
        try {
            const parsed = next.trim().length === 0 ? null : JSON.parse(next);
            this._invalid = false;
            this._error = '';
            this.removeAttribute('data-invalid');
            this.emit('change', { value: next, parsed });
        } catch (err) {
            const message = err instanceof Error ? err.message : String(err);
            this._invalid = true;
            this._error = message;
            this.setAttribute('data-invalid', '');
        }
    }

    async _ensureEditorMounted(): Promise<void> {
        if (this._editorView) return;
        if (this._initInFlight) return this._initInFlight;
        const host = this.renderRoot.querySelector('#cm-host');
        if (!host) return;
        this._initInFlight = this._init(host).finally(() => {
            this._initInFlight = null;
        });
        return this._initInFlight;
    }

    async _init(host: Element): Promise<void> {
        const cm = await loadCodeMirror();
        if (!this.isConnected || this._editorView) return;
        this._cm = cm;
        this._readonlyCompartment = new cm.Compartment();
        const keymap = [
            {
                key: 'Tab',
                run: (view: CmEditorViewLike) => {
                    if (view.state.readOnly) return false;
                    view.dispatch(view.state.replaceSelection('    ') as object);
                    return true;
                },
            },
            ...cm.defaultKeymap,
            ...cm.historyKeymap,
            {
                key: 'Mod-s',
                run: () => {
                    const view = this._editorView;
                    this.emit('save', { value: view === undefined || view === null ? '' : view.state.doc.toString() });
                    return true;
                },
            },
        ];
        this._editorView = new cm.EditorView({
            state: cm.EditorState.create({
                doc: this.value,
                extensions: [
                    cm.history(),
                    cm.lineNumbers(),
                    cm.json(),
                    cm.bracketMatching(),
                    cm.indentOnInput(),
                    cm.EditorView.lineWrapping,
                    cm.EditorState.tabSize.of(4),
                    this._readonlyCompartment.of(cm.EditorState.readOnly.of(this.readonly)),
                    this._editorTheme.extension(cm),
                    cm.keymap.of(keymap),
                    cm.EditorView.updateListener.of((update) => {
                        if (!update.docChanged) return;
                        const next = update.state.doc.toString();
                        if (next !== this.value || this.validateJson) {
                            this._emitEditorChange(next);
                        }
                    }),
                ],
            }),
            parent: host,
        });
    }

    _toggleFullscreen() {
        this.fullscreen = !this.fullscreen;
        queueMicrotask(() => {
            if (this._editorView) this._editorView.requestMeasure();
        });
    }

    override render(): TemplateResult {
        return html`
            <div class="editor-root">
                ${this.showToolbar ? html`
                    <div class="editor-toolbar">
                        <div class="editor-title">JSON</div>
                        <div class="toolbar-actions">
                            <button
                                class="icon-btn"
                                type="button"
                                title=${this.fullscreen ? 'Exit fullscreen' : 'Fullscreen'}
                                aria-label=${this.fullscreen ? 'Exit fullscreen' : 'Fullscreen'}
                                @click=${() => this._toggleFullscreen()}
                            >
                                <platform-icon name=${this.fullscreen ? 'minimize' : 'fullscreen'} size="16"></platform-icon>
                            </button>
                        </div>
                    </div>
                ` : null}
                <div id="cm-wrap"><div id="cm-host"></div></div>
                ${this._invalid ? html`<div class="json-error">${this._error}</div>` : null}
            </div>
        `;
    }
}

customElements.define('platform-json-editor', PlatformJsonEditor);
