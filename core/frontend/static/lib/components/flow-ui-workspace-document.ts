import { html, nothing, type LitElement } from 'lit';
import { styleMap } from 'lit/directives/style-map.js';
import { keyed } from 'lit/directives/keyed.js';
import { isPlainRecord } from '../events/payload.js';
import { needsDocumentSync, pendingDocumentChanges } from './document-save.js';
import type { FlowUIClient } from '../flow-ui/runtime/flow-ui-client.js';
import { flowUIGlyph } from '../flow-ui/utils/glyph.js';
import { viewerLabels } from './document-viewer-labels.js';
import './platform-button.js';

interface OpenFile {
    id: string;
    name: string;
    client: FlowUIClient;
    trigger: HTMLElement | null;
    controller: AbortController;
    config: Record<string, unknown> | null;
    error: keyof ReturnType<typeof viewerLabels>['file_viewer'] | '';
    dirty: boolean;
    mode: 'preview' | 'source';
}

/** One mounted editor per workspace. Switching layout never remounts the document. */
export class WorkspaceDocument {
    private file: OpenFile | null = null;
    private wide = false;
    private preferredWidth: number | undefined;

    private get width(): number {
        const preferred = this.preferredWidth ?? (this.file?.config?.handler === 'onlyoffice' ? 64 : 48);
        return Math.min(this.maximum, preferred);
    }
    private maximum = 64;
    private syncing = false;

    constructor(private readonly host: LitElement) {}

    get currentId() { return this.file?.config ? this.file.id : null; }

    get visible() { return this.file !== null; }

    coversChat(compact: boolean) { return this.visible && (compact || this.wide); }

    reset() {
        const store = this.file?.client.store;
        this.file?.controller.abort();
        this.file = null;
        if (store?.currentDocument === this) {
            delete store.currentDocument;
            store.emitChange();
        }
        this.syncing = false;
        this.wide = false;
        this.host.requestUpdate();
    }

    private focus() {
        void this.host.updateComplete.then(() => {
            // The split can reflow the message and push the initiating card below the visible feed.
            if (this.host.renderRoot.querySelector('section:not([inert])')) {
                this.file?.trigger?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
            }
            this.host.renderRoot.querySelector<HTMLElement>('.document-close')?.focus();
        });
    }

    async open(event: CustomEvent<unknown>, client: FlowUIClient | null) {
        if (!client || !isPlainRecord(event.detail) || typeof event.detail.fileId !== 'string') return;
        event.preventDefault();
        const { fileId, name } = event.detail;
        if (this.syncing) return;
        if (this.file?.id === fileId && this.file.client === client) {
            this.focus();
            return;
        }
        const trigger = event.composedPath().find(node => node instanceof HTMLElement);
        if (this.file && !await this.close(false)) return;
        if (client.disposed || !this.host.isConnected) return;
        const file: OpenFile = {
            id: fileId, name: typeof name === 'string' ? name : fileId, client,
            trigger: trigger instanceof HTMLElement ? trigger : null, controller: new AbortController(),
            config: null, error: '', dirty: false, mode: 'source',
        };
        this.file = file;
        this.host.requestUpdate();
        this.focus();
        await this.load(file);
    }

    private async load(file: OpenFile) {
        file.error = '';
        this.host.requestUpdate();
        try {
            const [config] = await Promise.all([
                file.client.documents.request(`/documents/api/v1/files/${encodeURIComponent(file.id)}/editor-config`,
                    { signal: file.controller.signal }),
                import('./platform-document-viewer-host.js'),
            ]);
            if (file !== this.file) return;
            if (!isPlainRecord(config) || config.file_id !== file.id || typeof config.handler !== 'string'
                || !isPlainRecord(config[config.handler]) || !isPlainRecord(config.capabilities)
                || config.capabilities.view !== true) throw new Error('flow-ui: invalid viewer response');
            file.config = config;
            if (typeof config.original_name === 'string') file.name = config.original_name;
            if (isPlainRecord(config.text) && config.text.default_view_mode === 'preview') file.mode = 'preview';
            file.client.store.currentDocument = this;
        } catch {
            if (file !== this.file) return;
            file.error = 'unavailable';
        }
        if (file.config) file.client.store.emitChange();
        this.host.requestUpdate();
    }

    async close(restore = true): Promise<boolean> {
        const file = this.file;
        if (!file || this.syncing) return false;
        // Text changes live in the editor until save completes. Office sync cannot flush them.
        if (file.dirty && file.config?.handler === 'text') {
            file.error = 'unsaved';
            this.host.requestUpdate();
            return false;
        }
        if (needsDocumentSync(file.config, file.dirty)) {
            this.syncing = true;
            file.error = '';
            this.host.requestUpdate();
            try {
                const result = await file.client.documents.request(`/documents/api/v1/files/${encodeURIComponent(file.id)}/sync`,
                    { method: 'POST', body: { close: true, dirty: file.dirty, settle_ms: 900 }, signal: file.controller.signal });
                if (!isPlainRecord(result) || result.file_id !== file.id || !Number.isSafeInteger(result.file_size)
                    || (file.dirty && (typeof result.checksum !== 'string' || !result.checksum))) {
                    throw new Error('Unexpected document sync receipt');
                }
            } catch {
                if (file === this.file) {
                    this.syncing = false;
                    file.error = 'close_failed';
                    this.host.requestUpdate();
                }
                return false;
            }
        }
        if (this.file !== file) return false;
        this.reset();
        if (restore) {
            await this.host.updateComplete;
            if (file.trigger?.isConnected) file.trigger.focus();
        }
        return true;
    }

    private resize(percent: number) {
        this.preferredWidth = Math.round(Math.max(36, Math.min(this.maximum, percent)));
        this.host.requestUpdate();
    }

    private separator(label: string) {
        return html`<div class="document-divider" role="separator" tabindex="0" aria-orientation="vertical"
            aria-label=${label} aria-valuenow=${this.width} aria-valuemin="36" aria-valuemax=${this.maximum}
            @keydown=${(event: KeyboardEvent) => {
                if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
                event.preventDefault();
                this.resize(this.width + (event.key === 'ArrowLeft' ? 2 : -2));
            }}
            @dblclick=${() => { this.preferredWidth = undefined; this.host.requestUpdate(); }}
            @pointerdown=${(event: PointerEvent) => {
                if (event.currentTarget instanceof HTMLElement) event.currentTarget.setPointerCapture(event.pointerId);
            }}
            @pointermove=${(event: PointerEvent) => {
                if (!(event.currentTarget instanceof HTMLElement) || !event.currentTarget.hasPointerCapture(event.pointerId)) return;
                const rect = this.host.renderRoot.querySelector('.work-area')?.getBoundingClientRect();
                if (!rect?.width) return;
                this.resize(100 * (rect.right - event.clientX) / rect.width);
            }}></div>`;
    }

    render(compact: boolean, available: number) {
        const file = this.file;
        if (!file) return nothing;
        // Keep a readable chat beside the document, even at maximum Office width.
        this.maximum = compact ? 64 : Math.min(64, Math.floor(100 * (available - 420) / available));
        const labels = viewerLabels().file_viewer;
        const config = file.config;
        const text = config?.text;
        const canSwitch = isPlainRecord(text) && (text.presentation === 'html' || text.presentation === 'markdown');
        const pending = file.dirty && config?.handler === 'onlyoffice';
        const download = !file.dirty && !this.syncing && isPlainRecord(config?.capabilities) && config.capabilities.download === true
            && typeof config.download_url === 'string' ? config.download_url : null;
        return html`<article class="workspace-document" aria-label=${file.name} style=${styleMap({'--document-width': this.width + '%'})}
            ?data-cover=${this.coversChat(compact)} aria-busy=${this.syncing || (!config && !file.error)}>
            ${this.coversChat(compact) ? nothing : this.separator(labels.resize_document)}
            <header>
                ${flowUIGlyph('file-text', 18)}
                <strong dir="auto" title=${file.name}>${file.name}</strong>
                ${canSwitch ? html`<button ?disabled=${this.syncing || file.dirty}
                    @click=${() => { file.mode = file.mode === 'preview' ? 'source' : 'preview'; this.host.requestUpdate(); }}>
                    ${labels[file.mode === 'preview' ? 'view_raw' : 'view_preview']}</button>` : nothing}
                ${download ? html`<a href=${download} download=${file.name} aria-label=${labels['download']}
                    title=${labels['download']}>${flowUIGlyph('download')}</a>` : nothing}
                ${compact ? nothing : html`<platform-button class="document-layout" variant="ghost" toolbar density="compact" icon-only
                    aria-label=${labels[this.wide ? 'show_chat' : 'restore']}
                    title=${labels[this.wide ? 'show_chat' : 'restore']}
                    @click=${() => { this.wide = !this.wide; this.host.requestUpdate(); }}>
                    ${flowUIGlyph(this.wide ? 'minimize' : 'expand')}</platform-button>`}
                ${pending ? html`<platform-button class="document-save-close" variant="primary" toolbar density="compact"
                    ?disabled=${this.syncing} @click=${() => this.close()}>${labels['save_close']}</platform-button>` : nothing}
                <button class="document-close" aria-label=${labels['close']} title=${labels['close']}
                    ?disabled=${this.syncing} @click=${() => this.close()}>${flowUIGlyph('close', 19)}</button>
            </header>
            ${this.syncing ? html`<p role="status">${labels['syncing']}</p>` : nothing}
            ${file.error ? html`<p role="alert">${labels[file.error]}
                ${file.error === 'close_failed' || !config ? html`<platform-button variant="secondary" density="compact"
                    @click=${() => config ? this.close() : this.load(file)}>${labels['retry']}</platform-button>` : nothing}</p>` : nothing}
            ${config ? keyed(file, html`<platform-document-viewer-host
                ?inert=${this.syncing} .fileId=${file.id} .openConfig=${config} .viewMode=${file.mode}
                .documents=${file.client.documents}
                @editor-error=${() => {
                    if (file !== this.file) return;
                    // A failed initial load is safe to retry. Keep an edited document mounted.
                    if (!file.dirty) file.config = null;
                    file.error = 'unavailable';
                    this.host.requestUpdate();
                }}
                @document-state=${(event: CustomEvent<{dirty: boolean}>) => {
                    file.dirty = pendingDocumentChanges(config.handler, file.dirty, event.detail.dirty);
                    if (!file.dirty && file.error === 'unsaved') file.error = '';
                    this.host.requestUpdate();
                }}><span slot="loading">${labels['loading']}</span></platform-document-viewer-host>`)
                : file.error ? nothing : html`<p role="status">${labels['loading']}</p>`}
        </article>`;
    }
}
