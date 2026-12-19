/**
 * platform-code-editor — CodeMirror viewer/editor для text/code в платформенных UI.
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { EditorThemeController } from '../codemirror/editor-theme.js';
import type { CmCompartmentLike, CmEditorViewLike, CmModule } from '../codemirror/variable-extensions.js';
import { loadCodeMirror } from '../codemirror/load.js';
import './platform-icon.js';

export class PlatformCodeEditor extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        value: { type: String },
        language: { type: String },
        readonly: { type: Boolean, reflect: true },
        showToolbar: { type: Boolean, attribute: 'show-toolbar' },
        fillParent: { type: Boolean, reflect: true, attribute: 'fill-parent' },
        lineWrapping: { type: Boolean, reflect: true, attribute: 'line-wrapping' },
        minHeight: { type: Number, attribute: 'min-height' },
        /** ``(cm) => Extension[]`` — расширения потребителя (автодополнение, подсветка переменных). */
        extensionsFactory: { attribute: false },
    };
    declare value: string;
    declare language: string;
    declare readonly: boolean;
    declare showToolbar: boolean;
    declare fillParent: boolean;
    declare lineWrapping: boolean;
    declare minHeight: number;
    declare extensionsFactory: ((cm: CmModule) => unknown[]) | null;

    private _cm: CmModule | null;
    private _editorView: CmEditorViewLike | null;
    private _readonlyCompartment: CmCompartmentLike | null;
    private _languageCompartment: CmCompartmentLike | null;
    private _wrappingCompartment: CmCompartmentLike | null;
    private _initInFlight: Promise<void> | null;
    private readonly _editorTheme = new EditorThemeController(this, () => this._editorView);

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
            .editor-root {
                display: flex;
                flex-direction: column;
                min-height: var(--code-editor-min-height, 220px);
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
                min-height: var(--code-editor-min-height, 220px);
                background: var(--bg-primary);
                color: var(--text-primary);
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
        `,
    ];

    constructor() {
        super();
        this.value = '';
        this.language = 'text';
        this.readonly = true;
        this.showToolbar = false;
        this.fillParent = false;
        this.lineWrapping = true;
        this.minHeight = 220;
        this.extensionsFactory = null;
        this._cm = null;
        this._editorView = null;
        this._readonlyCompartment = null;
        this._languageCompartment = null;
        this._wrappingCompartment = null;
        this._initInFlight = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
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
            this.style.setProperty('--code-editor-min-height', `${value}px`);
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
        if (changed.has('language') && this._languageCompartment) {
            this._editorView.dispatch({
                effects: this._languageCompartment.reconfigure(this._buildLanguageExtension()),
            });
        }
        if (changed.has('lineWrapping') && this._wrappingCompartment) {
            this._editorView.dispatch({
                effects: this._wrappingCompartment.reconfigure(this._buildWrappingExtension()),
            });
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

    _buildLanguageExtension(): unknown {
        if (!this._cm) return [];
        const lang = typeof this.language === 'string' && this.language.length > 0 ? this.language : 'text';
        if (lang === 'python' && this._cm.python) {
            return this._cm.python();
        }
        if ((lang === 'javascript' || lang === 'typescript') && this._cm.javascript) {
            return this._cm.javascript({ typescript: lang === 'typescript' });
        }
        if (lang === 'go' && this._cm.go) {
            return this._cm.go();
        }
        if (lang === 'csharp' && this._cm.csharp) {
            return this._cm.csharp();
        }
        if (lang === 'json' && this._cm.json) {
            return this._cm.json();
        }
        if (lang === 'html' && this._cm.html) {
            return this._cm.html({ matchClosingTags: false });
        }
        return [];
    }

    _buildWrappingExtension(): unknown {
        if (!this._cm) return [];
        if (this.lineWrapping || this.language === 'json') {
            return this._cm.EditorView.lineWrapping;
        }
        return [];
    }

    async _init(host: Element): Promise<void> {
        const cm = await loadCodeMirror();
        if (!this.isConnected || this._editorView) return;
        this._cm = cm;
        this._readonlyCompartment = new cm.Compartment();
        this._languageCompartment = new cm.Compartment();
        this._wrappingCompartment = new cm.Compartment();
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
                    cm.bracketMatching(),
                    cm.indentOnInput(),
                    cm.EditorState.tabSize.of(4),
                    this._readonlyCompartment.of(cm.EditorState.readOnly.of(this.readonly)),
                    this._languageCompartment.of(this._buildLanguageExtension()),
                    this._wrappingCompartment.of(this._buildWrappingExtension()),
                    this._editorTheme.extension(cm),
                    ...(typeof this.extensionsFactory === 'function' ? this.extensionsFactory(cm) : []),
                    cm.keymap.of(keymap),
                    cm.EditorView.updateListener.of((update: { docChanged: boolean; state: { doc: { toString(): string } } }) => {
                        if (!update.docChanged) return;
                        const next = update.state.doc.toString();
                        if (next !== this.value) {
                            this.value = next;
                            this.emit('change', { value: next });
                        }
                    }),
                ],
            }),
            parent: host,
        });
    }

    insertAtCursor(text: string): void {
        const insert = typeof text === 'string' ? text : '';
        if (this._editorView && this._cm) {
            this._editorView.dispatch(this._editorView.state.replaceSelection(insert) as object);
            const next = this._editorView.state.doc.toString();
            this.value = next;
            this.emit('change', { value: next });
            return;
        }
        this.value = `${this.value}${insert}`;
        this.emit('change', { value: this.value });
    }

    override render(): TemplateResult {
        return html`
            <div class="editor-root">
                ${this.showToolbar ? html`
                    <div class="editor-toolbar">
                        <div class="editor-title">${this.language}</div>
                    </div>
                ` : null}
                <div id="cm-wrap"><div id="cm-host"></div></div>
            </div>
        `;
    }
}

customElements.define('platform-code-editor', PlatformCodeEditor);
