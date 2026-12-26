import { css, html, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import type { PlatformElement } from '../../platform-element/index.js';
import type { ControllerFor } from '../../base/use-resource.js';
import type { IndexedDocument } from '../../events/resources/rag-documents.resource.js';
import { formatPlatformDate } from '../../utils/format-platform-date.js';
import { FileDropZone, fileDropZoneStyles } from '../file-drop-zone.js';
import { platformConfirm } from '../platform-confirm-modal.js';
import '../platform-button.js';
import '../platform-file-card.js';
import '../platform-spinner.js';

export const ragDocumentStyles = [fileDropZoneStyles, css`
    .docs-list {
        container: rag-documents / inline-size;
        display: grid;
        grid-template-columns: minmax(0, 1fr);
        gap: var(--space-2);
    }
    .doc-meta, .doc-status, .doc-feedback {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: var(--space-1) var(--space-2);
        overflow-wrap: anywhere;
        color: var(--text-secondary);
        font-size: var(--text-sm);
    }
    .doc-status {
        font-weight: var(--font-medium);
        gap: var(--space-1);
        color: var(--accent);
        transition: var(--motion-transition-colors);
    }
    .doc-meta { column-gap: var(--space-3); }
    .doc-pages {
        display: flex;
        align-items: center;
        gap: var(--space-2);
        color: var(--text-secondary);
        font-size: var(--text-sm);
        font-variant-numeric: tabular-nums;
    }
    .doc-pages span { flex: 1; min-width: 0; overflow-wrap: anywhere; }
    .doc-meta .doc-error { flex-basis: 100%; }
    @container rag-documents (max-width: 21rem) {
        .doc-meta { display: grid; grid-template-columns: minmax(0, 1fr); }
        .doc-status { flex-wrap: nowrap; }
        .doc-status::before { flex-shrink: 0; }
    }
    .doc-status::before {
        content: '';
        width: var(--space-2);
        height: var(--space-2);
        background: currentColor;
        border-radius: var(--radius-full);
    }
    .doc-status[data-status="completed"] { color: var(--success); }
    .doc-status[data-status="failed"], .doc-error { color: var(--error); }
    .doc-error { overflow-wrap: anywhere; font-size: var(--text-sm); }
    .doc-feedback { justify-content: center; padding-block: var(--space-3); }
`];

/** One subscription per mounted view. The operation owns requests and rows across views. */
export class RagDocuments {
    private readonly docs: ControllerFor<'rag/documents'>;
    private readonly uploadOp: ControllerFor<'rag/document_upload'>;
    private readonly removeOp: ControllerFor<'rag/document_remove'>;
    private current = '';
    readonly files = new FileDropZone({
        onFile: file => this.upload(file),
        onMultiple: () => this.host.toast('platform:file_picker.error_single_file', { type: 'warning' }),
    });

    constructor(
        private readonly host: PlatformElement,
        private readonly namespace: () => string,
        private readonly metadata: () => Record<string, unknown> = () => ({}),
    ) {
        this.docs = host.useOp('rag/documents');
        this.uploadOp = host.useOp('rag/document_upload');
        this.removeOp = host.useOp('rag/document_remove');
        host.addController(this);
    }

    hostConnected() {
        this.host.requestUpdate();
    }

    hostUpdate() {
        if (!this.host.isConnected) return;
        const next = this.namespace();
        if (next === this.current) return;
        this.release();
        if (!next) return;
        this.current = next;
        this.docs.watch({ namespace_id: next });
        if (this.list?.readers === 1) this.reload();
    }

    hostDisconnected() {
        this.release();
    }

    private release() {
        if (this.current) this.docs.unwatch({ namespace_id: this.current });
        this.current = '';
    }

    private get list() {
        return this.current ? this.docs.state.lists[this.current] : undefined;
    }

    get count() { return this.list?.page?.total ?? null; }
    get uploading() { return this.uploadOp.busy; }

    private reload(query = this.list?.query) {
        if (!this.current || this.list?.requestId) return;
        void this.docs.run({ namespace_id: this.current, ...query });
    }

    private pager() {
        const list = this.list;
        if (!list?.page) return nothing;
        const { offset, limit, total } = list.page;
        if (!offset && total <= limit) return nothing;
        const end = offset + list.items.length;
        const previous = Math.max(0, Math.min(offset - limit, Math.floor((total - 1) / limit) * limit));
        return html`
            <div class="doc-pages">
                <span role="status">${list.items.length
                    ? this.host.t('rag_documents.range', { start: offset + 1, end, total }, 'platform')
                    : this.host.t('rag_documents.page_empty', null, 'platform')}</span>
                <platform-button icon-only density="compact" variant="secondary" icon="chevron-left"
                    aria-label=${this.host.t('rag_documents.previous', null, 'platform')}
                    ?disabled=${!!list.requestId || !offset} @click=${() => this.reload({ offset: previous, limit })}></platform-button>
                <platform-button icon-only density="compact" variant="secondary" icon="chevron-right"
                    aria-label=${this.host.t('rag_documents.next', null, 'platform')}
                    ?disabled=${!!list.requestId || end >= total || !list.items.length}
                    @click=${() => this.reload({ offset: end, limit })}></platform-button>
            </div>`;
    }

    upload(file: File) {
        const namespace = this.namespace();
        if (!namespace) throw new Error('RagDocuments: namespace required for upload');
        if (this.uploading || namespace !== this.current || !this.host.isConnected) return;
        void this.uploadOp.run({ namespace_id: namespace, file, metadata: this.metadata(), suppressSuccessToast: true });
    }

    private async remove(doc: IndexedDocument) {
        const namespace = this.current;
        if (!namespace || this.removeOp.busy) return;
        const confirmed = await platformConfirm(this.host.t('rag_documents.confirm', { name: doc.name }, 'platform'), {
            title: this.host.t('rag_documents.delete_title', null, 'platform'),
            confirmText: this.host.t('rag_documents.delete_title', null, 'platform'),
            variant: 'danger', confirmVariant: 'danger',
        });
        if (confirmed !== true || !this.host.isConnected || this.removeOp.busy || this.namespace() !== namespace
            || !this.list?.items.some(item => item.document_id === doc.document_id && item.name === doc.name)) return;
        await this.removeOp.run({ namespace_id: namespace, document_id: doc.document_id });
    }

    private status(value: string | undefined) {
        switch (value) {
            case 'completed': return this.host.t('rag_documents.indexed', null, 'platform');
            case 'failed': return this.host.t('rag_documents.failed', null, 'platform');
            case 'pending': return this.host.t('rag_documents.pending', null, 'platform');
            default: return this.host.t('rag_documents.processing', null, 'platform');
        }
    }

    private row(doc: IndexedDocument) {
        const date = doc.created_at || doc.metadata?.created_at;
        const chunks = doc.chunks_count ?? doc.metadata?.chunks_count;
        const error = doc.metadata?.error_message;
        const remove = this.host.t('rag_documents.remove', { name: doc.name }, 'platform');
        return html`
            <platform-file-card class="document-card" action="preview" .fileName=${doc.name} .itemKey=${doc.document_id}>
                <div slot="metadata" class="doc-meta">
                    <span class="doc-status" data-status=${doc.status ?? 'processing'}>${this.status(doc.status)}</span>
                    ${typeof chunks === 'number' && chunks > 0
                        ? html`<span>${this.host.t('rag_documents.chunks', { count: chunks }, 'platform')}</span>` : nothing}
                    ${typeof date === 'string' && date
                        ? html`<time datetime=${date}>${formatPlatformDate(date, this.host.bus.getState().i18n.locale)}</time>` : nothing}
                    ${doc.status === 'failed' && typeof error === 'string' && error
                        ? html`<span class="doc-error">${error}</span>` : nothing}
                </div>
                <platform-button slot="actions" variant="ghost" icon-only icon="trash" danger density="compact"
                    aria-label=${remove} title=${remove} ?disabled=${this.removeOp.busy}
                    @click=${() => this.remove(doc)}></platform-button>
            </platform-file-card>
        `;
    }

    render(empty: { label: string; hint?: string | undefined }) {
        const list = this.list;
        if (list?.failed) return html`
            <div class="doc-feedback">
                <span role="alert">${this.host.t('rag_documents.unavailable', null, 'platform')}</span>
                <platform-button variant="secondary" density="compact" @click=${() => this.reload()}>
                    ${this.host.t('rag_documents.retry', null, 'platform')}
                </platform-button>
            </div>`;
        if (!list || (list.requestId && !list.items.length)) return html`
            <div class="doc-feedback" role="status">
                <platform-spinner size="xs" aria-hidden="true"></platform-spinner>
                ${this.host.t('rag_documents.loading', null, 'platform')}
            </div>`;
        if (!list.items.length && list.page?.offset) return this.pager();
        if (!list.items.length) return this.files.renderButton({ ...empty, disabled: this.uploading });
        return this.files.renderTarget(html`
            ${this.pager()}
            <div class="docs-list" aria-busy=${list.requestId !== null ? 'true' : 'false'}>
                ${repeat(list.items, doc => doc.document_id, doc => this.row(doc))}
            </div>
        `);
    }
}
