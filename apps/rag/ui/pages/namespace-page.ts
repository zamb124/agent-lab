/**
 * NamespacePage — детальная страница namespace: список документов + drop-zone.
 *
 * Маршрут `/rag/namespaces/:namespaceId` (router.effect передаёт namespaceId
 * как property). При смене namespaceId вызывает `useOp('rag/documents')` для
 * перезагрузки. Загрузка/удаление документа — отдельные ops; статус
 * индексации и список — через `rag/documents` (`extraReducer` /
 * `extraEffect` на `rag/document/status_updated`).
 */

import { formatPlatformDate } from '@platform/lib/utils/format-platform-date.js';
import '@platform/lib/components/platform-button.js';
import { fileDropZoneStyles, FileDropZone } from '@platform/lib/components/file-drop-zone.js';
import { resultCard } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import type { PropertyValues } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { resolveFileIconKey } from '@platform/lib/utils/file-icons.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-empty-state.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';

interface RagDocument {
    name?: string;
    document_id?: string;
    created_at?: string | number | Date;
    status?: string;
    chunks_count?: number;
    metadata?: Record<string, unknown>;
    [key: string]: unknown;
}

function isRagDocument(value: unknown): value is RagDocument {
    return isPlainRecord(value);
}

function documentList(value: unknown): RagDocument[] {
    if (value === undefined || value === null) {
        return [];
    }
    if (!Array.isArray(value)) {
        throw new Error('NamespacePage: documents must be an array');
    }
    const rows: RagDocument[] = [];
    for (const item of value) {
        if (!isRagDocument(item)) {
            throw new Error('NamespacePage: document must be an object');
        }
        rows.push(item);
    }
    return rows;
}

const ACCEPT_TYPES = '.pdf,.docx,.doc,.txt,.md,.html,.csv,.xlsx,.pptx';

export class NamespacePage extends PlatformPage {
    static i18nNamespace = 'rag';

    declare namespaceId: string;
    private readonly files = new FileDropZone({
        onFile: file => this._uploadFile(file),
        onMultiple: () => this.toast('platform:file_picker.error_single_file', { type: 'warning' }),
    });
    private _docs: OpController;
    private _upload: OpController;
    private _remove: OpController;
    private _namespaces: ResourceController;

    static override properties = {
        namespaceId: { type: String },
    };

    static override styles = [
        PlatformPage.styles,
        fileDropZoneStyles,
        css`
            :host { display: flex; flex-direction: column; height: 100%; }
            .documents-list { flex: 1; display: flex; flex-direction: column; gap: var(--space-3); }
            .document-card { ${resultCard} }
            .document-header { display: flex; justify-content: space-between; align-items: start; gap: var(--space-2); }
            .document-name { overflow-wrap: anywhere; font-size: var(--text-base); font-weight: var(--font-semibold); color: var(--text-primary); }
            .document-meta { display: flex; flex-wrap: wrap; gap: var(--space-1) var(--space-4); font-size: var(--text-sm); color: var(--text-tertiary); }
            .document-header > :first-child { min-width: 0; }
            .document-header platform-button { flex: none; }
            platform-empty-state { flex: 1; margin-top: var(--space-6); }
            .file-drop-target { margin-top: var(--space-6); }
        `,
    ];

    constructor() {
        super();
        this.namespaceId = '';
        this._docs = this.useOp('rag/documents');
        this._upload = this.useOp('rag/document_upload');
        this._remove = this.useOp('rag/document_remove');
        this._namespaces = this.useResource('rag/namespaces', { autoload: true });
    }

    override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        if (changed.has('namespaceId') && typeof this.namespaceId === 'string' && this.namespaceId.length > 0) {
            if (this._docs.state.loadedNamespaceId !== this.namespaceId) {
                this._docs.run({ namespace_id: this.namespaceId });
            }
        }
    }

    private _goBack() { this.navigate('namespaces'); }

    private _uploadFile(file: File) {
        if (!this.namespaceId) {
            throw new Error('NamespacePage: namespaceId is empty, cannot upload');
        }
        if (this._upload.busy) return;
        this._upload.run({ namespace_id: this.namespaceId, file, metadata: {} });
    }

    private async _deleteDocument(documentId: string): Promise<void> {
        if (!this.namespaceId) {
            throw new Error('NamespacePage: namespaceId is empty, cannot delete');
        }
        const namespace = this.namespaceId;
        if (!documentId || this._remove.busy) return;
        if (!(await platformConfirm(this.t('namespace_detail.delete_confirm')))) return;
        if (!this.isConnected || namespace !== this.namespaceId || this._remove.busy) return;
        this._remove.run({ namespace_id: this.namespaceId, document_id: documentId });
    }

    private _statusLabel(doc: RagDocument): string {
        switch (doc.status) {
            case 'completed':
                return this.t('namespace_detail.status_indexed');
            case 'failed':
                return this.t('namespace_detail.status_failed');
            default:
                return this.t('namespace_detail.status_processing');
        }
    }

    private _findNamespace(): Record<string, unknown> | null {
        for (const ns of this._namespaces.items) {
            if (ns.name === this.namespaceId) return ns;
        }
        return null;
    }

    override render() {
        const namespace = this._findNamespace();
        const uploading = this._upload.busy;
        const documents = documentList(this._docs.state.items);
        const loading = this._docs.busy;

        if (!namespace && !this._namespaces.loading) {
            return html`<platform-empty-state icon="folder" title=${this.t('namespace_detail.not_found')}></platform-empty-state>`;
        }

        const crumbLabel = namespace && typeof namespace.name === 'string' && namespace.name.length > 0
            ? namespace.name
            : this.namespaceId;
        return html`
            <page-header breadcrumb-label=${crumbLabel} .title=${namespace ? namespace.name : this.namespaceId}
                .subtitle=${this.t('namespace_detail.documents_count', { count: documents.length })}>
                <platform-button slot="leading" variant="ghost" density="compact" icon-only icon="arrow-left"
                    aria-label=${this.t('namespace_detail.back')} @click=${this._goBack}></platform-button>
                <platform-button slot="actions" icon="upload"
                    aria-label=${uploading ? this.t('namespace_detail.uploading_short') : this.t('namespace_detail.upload_button')}
                    variant="primary" @click=${this.files.open} ?loading=${uploading}></platform-button>
            </page-header>

            ${this.files.renderInput(uploading, ACCEPT_TYPES)}

            ${loading ? html`
                <platform-empty-state loading></platform-empty-state>
            ` : documents.length === 0 ? this.files.renderButton({
                label: uploading ? this.t('namespace_detail.uploading_document') : this.t('namespace_detail.drop_here'),
                hint: uploading ? undefined : this.t('namespace_detail.drop_or_choose'),
                disabled: uploading,
            }) : html`
                <div class="documents-list">
                    ${documents.map((doc) => html`
                        <div class="document-card">
                            <div class="document-header">
                                <div>
                                    <div class="document-name">
                                        <platform-icon file-icon name=${resolveFileIconKey(doc.name === undefined || doc.name === null ? '' : String(doc.name), '')} size="16"></platform-icon>
                                        ${doc.name}
                                    </div>
                                    <div class="document-meta">
                                        ${doc.created_at === undefined || doc.created_at === null ? '' : html`<span>${this.t('namespace_detail.created_at_label')} ${formatPlatformDate(doc.created_at, this.platformLocale)}</span>`}
                                        <span class="doc-status" data-status=${doc.status === undefined ? '' : doc.status}>${this._statusLabel(doc)}</span>
                                        ${doc.status === 'failed' && doc.metadata && typeof doc.metadata.error_message === 'string' ? html`<span>${doc.metadata.error_message}</span>` : ''}
                                    </div>
                                </div>
                                <platform-button variant="ghost" danger icon-only icon="trash"
                                    ?disabled=${this._remove.busy || !doc.document_id}
                                    aria-label=${this.t('namespace_detail.delete_button_title')}
                                    @click=${() => this._deleteDocument(String(doc.document_id))}></platform-button>
                            </div>
                        </div>
                    `)}
                </div>
            `}
        `;
    }
}

customElements.define('rag-namespace-page', NamespacePage);
