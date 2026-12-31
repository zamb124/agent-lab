/**
 * platform-document-text-viewer — Lit viewer для text handler (CodeMirror / HTML preview / Markdown preview).
 */
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { documentLabel } from './document-viewer-labels.js';
import { isPlainRecord } from '../events/payload.js';

function editorValue(event: Event, label: string): string {
    if (!(event instanceof CustomEvent) || !isPlainRecord(event.detail)) {
        throw new Error(`platform-document-text-viewer: ${label} detail must be an object`);
    }
    const value = event.detail.value;
    if (typeof value !== 'string') {
        throw new Error(`platform-document-text-viewer: ${label} value must be a string`);
    }
    return value;
}
import './platform-button.js';
import './platform-json-editor.js';
import './platform-code-editor.js';
import './platform-markdown-editor.js';

type PresentationMode = 'html' | 'markdown' | 'code';
type ViewMode = 'preview' | 'source';

function contentTypeBase(contentType: unknown): string {
    if (typeof contentType !== 'string') return '';
    const head = contentType.split(';', 1)[0];
    if (head === undefined) {
        throw new Error('platform-document-text-viewer: content type segment missing');
    }
    return head.trim();
}

function languageFromFileName(originalName: unknown, contentType: unknown): string {
    const normalizedType = contentTypeBase(contentType);
    const name = typeof originalName === 'string' ? originalName : '';
    if (normalizedType === 'application/json' || name.toLowerCase().endsWith('.json')) {
        return 'json';
    }
    const dotIndex = name.lastIndexOf('.');
    if (dotIndex < 0) {
        return 'text';
    }
    const extension = name.slice(dotIndex + 1).toLowerCase();
    const extensionMap: Record<string, string> = {
        js: 'javascript',
        mjs: 'javascript',
        cjs: 'javascript',
        ts: 'typescript',
        py: 'python',
        go: 'go',
        cs: 'csharp',
        md: 'text',
        txt: 'text',
        yaml: 'text',
        yml: 'text',
        xml: 'text',
        html: 'text',
        css: 'text',
        sh: 'text',
    };
    const mapped = extensionMap[extension];
    if (mapped) {
        return mapped;
    }
    return 'text';
}

function normalizePresentation(value: unknown): PresentationMode {
    if (value === 'html' || value === 'markdown' || value === 'code') {
        return value;
    }
    return 'code';
}

function normalizeViewMode(value: unknown, presentation: PresentationMode): ViewMode {
    if (presentation === 'code') {
        return 'source';
    }
    if (value === 'preview' || value === 'source') {
        return value;
    }
    return 'preview';
}

export class PlatformDocumentTextViewer extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        streamUrl: { type: String, attribute: 'stream-url' },
        saveUrl: { type: String, attribute: 'save-url' },
        originalName: { type: String, attribute: 'original-name' },
        contentType: { type: String, attribute: 'content-type' },
        editMode: { type: Boolean, attribute: 'edit-mode' },
        presentation: { type: String },
        viewMode: { type: String, attribute: 'view-mode' },
    };
    declare streamUrl: string;
    declare saveUrl: string;
    declare originalName: string;
    declare contentType: string;
    declare editMode: boolean;
    declare presentation: string;
    declare viewMode: string;

    private _content: string;
    private _loading: boolean;
    private _error: string;
    private _saveStatus: string;
    private _saving = false;
    private _dirty = false;
    private _loadGeneration: number;
    private _loadRequest: AbortController | null = null;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                flex: 1;
                min-width: 0;
                min-height: 0;
                height: 100%;
            }
            .state {
                display: flex;
                align-items: center;
                justify-content: center;
                flex: 1;
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
            .state-error {
                color: var(--error);
            }
            .toolbar {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                padding: var(--space-2) var(--space-3);
                border-bottom: 1px solid var(--glass-border-subtle);
                background: var(--glass-solid-medium);
            }
            .status {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }
            .editor-shell {
                display: flex;
                flex: 1;
                min-height: 0;
            }
            platform-json-editor,
            platform-code-editor,
            platform-markdown-editor {
                flex: 1;
                min-height: 0;
            }
            .html-preview-frame {
                flex: 1;
                min-width: 0;
                min-height: 0;
                width: 100%;
                height: 100%;
                border: 0;
                background: #fff;
            }
            .markdown-preview-shell {
                display: flex;
                flex: 1;
                min-height: 0;
                overflow: auto;
                padding: var(--space-4);
                background: var(--bg-primary);
            }
            .markdown-preview-shell platform-markdown-editor {
                width: 100%;
                max-width: 920px;
                margin: 0 auto;
                --markdown-editor-min-height: 0;
                --markdown-editor-body-min-height: 0;
                --markdown-editor-body-max-height: none;
            }
        `,
    ];

    constructor() {
        super();
        this.streamUrl = '';
        this.saveUrl = '';
        this.originalName = '';
        this.contentType = '';
        this.editMode = false;
        this.presentation = 'code';
        this.viewMode = 'source';
        this._content = '';
        this._loading = false;
        this._error = '';
        this._saveStatus = '';
        this._loadGeneration = 0;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (this.hasUpdated && this._loading) this.requestUpdate('streamUrl', undefined);
    }

    override disconnectedCallback(): void {
        this._loadRequest?.abort();
        super.disconnectedCallback();
    }

    protected override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('streamUrl') && this.isConnected) void this._loadContent();
    }

    get _resolvedPresentation(): PresentationMode {
        return normalizePresentation(this.presentation);
    }

    get _resolvedViewMode(): ViewMode {
        return normalizeViewMode(this.viewMode, this._resolvedPresentation);
    }

    get _isPreviewMode(): boolean {
        const presentation = this._resolvedPresentation;
        return this._resolvedViewMode === 'preview'
            && (presentation === 'html' || presentation === 'markdown');
    }

    private async _loadContent() {
        this._loadRequest?.abort();
        this._loadRequest = null;
        this._loadGeneration++;
        this._saving = false;
        this._dirty = false;
        this._saveStatus = '';
        const streamUrl = this.streamUrl;
        if (typeof streamUrl !== 'string' || streamUrl.length === 0) {
            this._loading = false;
            this._error = documentLabel(this, 'missing_stream_url');
            return;
        }
        const request = new AbortController();
        this._loadRequest = request;
        this._loading = true;
        this._error = '';
        try {
            const response = await fetch(streamUrl, { signal: request.signal });
            if (request.signal.aborted) return;
            if (!response.ok) {
                this._error = documentLabel(this, 'load_failed', { status: String(response.status) });
                return;
            }
            const text = await response.text();
            if (!request.signal.aborted) this._content = text;
        } catch (error) {
            if (!request.signal.aborted) this._error = error instanceof Error ? error.message : String(error);
        } finally {
            if (!request.signal.aborted) {
                this._loadRequest = null;
                this._loading = false;
                this.requestUpdate();
            }
        }
    }

    async _saveContent(value: string): Promise<void> {
        if (this._isPreviewMode) {
            return;
        }
        const saveUrl = this.saveUrl;
        if (typeof saveUrl !== 'string' || saveUrl.length === 0) {
            return;
        }
        if (this._saving || !this._dirty) return;
        const generation = this._loadGeneration;
        this._saving = true;
        this._saveStatus = documentLabel(this, 'saving');
        this.requestUpdate();
        try {
            const response = await fetch(saveUrl, {
                method: 'POST',
                headers: { 'Content-Type': 'text/plain; charset=utf-8' },
                body: value,
            });
            if (generation !== this._loadGeneration) return;
            if (!response.ok) {
                this._saveStatus = documentLabel(this, 'save_failed', { status: String(response.status) });
                return;
            }
            this._dirty = value !== this._content;
            this._saveStatus = this._dirty ? '' : documentLabel(this, 'saved');
            this.emit('document-state', { dirty: this._dirty });
        } catch {
            if (generation === this._loadGeneration) this._saveStatus = documentLabel(this, 'save_network_error');
        } finally {
            if (generation === this._loadGeneration) {
                this._saving = false;
                this.requestUpdate();
            }
        }
    }

    _onSave(event: Event) {
        if (this._isPreviewMode) {
            return;
        }
        void this._saveContent(editorValue(event, 'save'));
    }

    _onChange(event: Event) {
        if (this._isPreviewMode) {
            return;
        }
        this._content = editorValue(event, 'change');
        this._dirty = true;
        if (!this._saving) this._saveStatus = '';
        this.requestUpdate();
        this.emit('document-state', { dirty: true });
    }

    _renderHtmlPreview() {
        return html`
            <iframe
                class="html-preview-frame"
                title=${this.originalName || documentLabel(this, 'html_preview')}
                sandbox=""
                srcdoc=${this._content}
            ></iframe>
        `;
    }

    _renderMarkdownPreview() {
        return html`
            <div class="markdown-preview-shell">
                <platform-markdown-editor
                    readonly
                    view-mode="preview"
                    .value=${this._content}
                    ?show-primary=${false}
                    ?show-attach=${false}
                    ?show-discard=${false}
                    ?show-format-toggle=${false}
                ></platform-markdown-editor>
            </div>
        `;
    }

    _renderSourceEditor() {
        const language = languageFromFileName(this.originalName, this.contentType);
        const readonly = !this.editMode;
        const showToolbar = this.editMode && typeof this.saveUrl === 'string' && this.saveUrl.length > 0;
        return html`
            ${showToolbar ? html`
                <div class="toolbar">
                    <platform-button toolbar density="compact" variant="primary" ?disabled=${this._saving || !this._dirty}
                        @click=${() => this._saveContent(this._content)}>${documentLabel(this, 'save')}</platform-button>
                    <span class="status" role="status">${this._saveStatus || documentLabel(this, 'save_hint')}</span>
                </div>
            ` : nothing}
            <div class="editor-shell">
                ${language === 'json' ? html`
                    <platform-json-editor
                        fill-parent
                        .value=${this._content}
                        .readonly=${readonly}
                        .showToolbar=${false}
                        .minHeight=${120}
                        @save=${this._onSave}
                        @change=${this._onChange}
                    ></platform-json-editor>
                ` : html`
                    <platform-code-editor
                        fill-parent
                        .value=${this._content}
                        .language=${language}
                        .readonly=${readonly}
                        .lineWrapping=${true}
                        .minHeight=${120}
                        @save=${this._onSave}
                        @change=${this._onChange}
                    ></platform-code-editor>
                `}
            </div>
        `;
    }

    override render(): TemplateResult {
        if (this._loading) {
            return html`<div class="state">${documentLabel(this, 'loading')}</div>`;
        }
        if (this._error) {
            return html`<div class="state state-error">${this._error}</div>`;
        }
        if (this._isPreviewMode && this._resolvedPresentation === 'html') {
            return this._renderHtmlPreview();
        }
        if (this._isPreviewMode && this._resolvedPresentation === 'markdown') {
            return this._renderMarkdownPreview();
        }
        return this._renderSourceEditor();
    }
}

customElements.define('platform-document-text-viewer', PlatformDocumentTextViewer);
