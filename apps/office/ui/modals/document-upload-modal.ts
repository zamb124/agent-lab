/** Office owns the binding. Files owns the transfer. A retry resumes at the first unconfirmed step. */
import { renderSupportLink } from '@platform/lib/components/support-link.js';
import { html, css, nothing, type CSSResultGroup, type PropertyDeclarations } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformFormModal } from '@platform/lib/components/glass-form-modal.js';
import { FileDropZone, fileDropZoneStyles } from '@platform/lib/components/file-drop-zone.js';
import { progressStyles, renderProgress } from '@platform/lib/components/progress.js';
import { menuTrigger } from '@platform/lib/styles/shared/action-menu.styles.js';
import { buildOfficeDocumentFileCreateSpecJson } from '@platform/lib/utils/file-create-spec.js';
import { registerModalKind } from '@platform/lib/utils/modal-registry.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformNamespaceHeader } from '@platform/lib/utils/platform-namespace-header.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-file-card.js';
import '@platform/lib/components/platform-price-chip.js';

interface UploadEntry {
    key: number;
    file: File;
    fileId?: string;
    registrationDenied?: boolean;
    percent: number;
    status: 'pending' | 'uploading' | 'registering' | 'done' | 'failed' | 'stopped' | 'unconfirmed';
}

export class OfficeDocumentUploadModal extends PlatformFormModal {
    static modalKind = 'office.document_upload';
    static i18nNamespace = 'documents';

    static override properties: PropertyDeclarations = {
        catalogId: { type: String },
        initialFiles: { attribute: false },
    };
    declare catalogId: string;
    declare initialFiles: File[];
    private readonly files = new FileDropZone({ onFiles: files => this.addFiles(files) });

    private readonly catalogs = this.useResource('office/catalogs');
    private readonly transfer = this.useOp('platform/file_create');
    private readonly register = this.useOp('office/document_upload');
    private readonly entries: UploadEntry[] = [];
    private abort = new AbortController();
    private nextKey = 0;
    private readonly namespace = platformNamespaceHeader(this.bus)['X-Platform-Namespace'];
    private readonly identity = this.select(state => ({
        company: state.auth.activeCompanyId, user: state.auth.user?.user_id,
    }));
    private owner?: { company: string | null; user: unknown };

    static override styles: CSSResultGroup = [
        PlatformFormModal.styles,
        fileDropZoneStyles,
        progressStyles,
        css`
            .form-grid, .file-list { display: grid; min-width: 0; grid-template-columns: minmax(0, 1fr); }
            .file-list { gap: var(--space-2); }
            .index-cost {
                display: flex; align-items: center; gap: var(--space-2); margin: var(--space-3) 0 0;
                font-size: var(--text-sm); color: var(--text-secondary);
            }
            .index-cost platform-price-chip { flex: none; margin: 0; }
            .summary, .status {
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                color: var(--text-secondary);
            }
            .summary { margin: 0; }
            .remove { ${menuTrigger} }
            .status { display: grid; gap: var(--space-2); margin-top: var(--space-1); }
            .status-line { display: flex; gap: var(--space-2); align-items: center; }
            .status-line platform-icon { flex: none; }
            .failed .status, .unconfirmed .status { color: var(--error); }
            .done .status { color: var(--success); }
            .summary.error { color: var(--error); }
        `,
    ];

    constructor() {
        super();
        this.size = 'md';
        this.catalogId = '';
        this.initialFiles = [];
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (this.owner) return;
        this.owner = this.identity.value;
        if (this.initialFiles.length) {
            this.addFiles(this.initialFiles);
            void this._performSave();
        }
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        // GlassModal moves the connected element into a body portal on open.
        if (!this.isConnected) this.abort.abort();
    }

    override async close(): Promise<void> {
        if (await this.closeWithConfirmation()) this.abort.abort();
    }

    private active(): boolean {
        return this.isConnected && !this.closing
            && this.owner?.user === this.identity.value.user
            && this.owner?.company === this.identity.value.company
            && this.namespace === platformNamespaceHeader(this.bus)['X-Platform-Namespace'];
    }

    private addFiles(files: FileList | File[]): void {
        if (this.loading || !files.length) return;
        for (const file of Array.from(files)) {
            this.entries.push({ key: ++this.nextKey, file, percent: 0, status: 'pending' });
        }
        this.isDirty = true;
        this.requestUpdate();
    }

    private async removeEntry(entry: UploadEntry): Promise<void> {
        if (this.loading || entry.status === 'done') return;
        const index = this.entries.indexOf(entry);
        if (index < 0) return;
        this.entries.splice(index, 1);
        this.isDirty = this.entries.some(item => item.status !== 'done');
        this.requestUpdate();
        await this.updateComplete;
        const buttons = this.renderRoot.querySelectorAll<HTMLButtonElement>('.remove');
        (buttons[index] ?? buttons[buttons.length - 1] ?? this.renderRoot.querySelector<HTMLButtonElement>('.drop-zone'))?.focus();
    }

    private remaining(): UploadEntry[] {
        return this.entries.filter(entry => entry.status === 'pending' || entry.status === 'failed' || entry.status === 'stopped');
    }

    private async submitEntry(entry: UploadEntry): Promise<void> {
        if (!entry.fileId) {
            entry.status = 'uploading';
            entry.percent = 0;
            this.requestUpdate();
            const result = await this.transfer.run({
                file: entry.file,
                namespace: this.namespace,
                spec: buildOfficeDocumentFileCreateSpecJson({ namespaceId: this.namespace, catalogId: this.catalogId }),
                signal: this.abort.signal,
                onProgress: ({ loaded, total }: { loaded: number; total: number }) => {
                    if (!this.active()) {
                        this.abort.abort();
                        return;
                    }
                    if (this.abort.signal.aborted) return;
                    entry.percent = Math.floor(loaded * 100 / total);
                    this.requestUpdate();
                },
            });
            if (!this.active()) return;
            if (this.abort.signal.aborted) {
                entry.status = 'stopped';
                return;
            }
            if (!isPlainRecord(result) || typeof result.file_id !== 'string' || !result.file_id) {
                // The final acknowledgement can be lost after all parts have reached Files.
                const status = this.transfer.failureStatus;
                const rejected = status !== null && status >= 400 && status < 500 && status !== 408;
                entry.status = entry.percent === 100 && !rejected ? 'unconfirmed' : 'failed';
                return;
            }
            entry.fileId = result.file_id;
        }
        entry.status = 'registering';
        this.requestUpdate();
        const document = await this.register.run({
            file_id: entry.fileId, catalog_id: this.catalogId, namespace: this.namespace,
        });
        entry.registrationDenied = document === null && this.register.failureStatus === 403;
        entry.status = document === null ? 'failed' : 'done';
    }

    override async _performSave(): Promise<void> {
        if (this.loading) return;
        if (!this.active()) {
            this.dismissStaleUpload();
            return;
        }
        if (!this.catalogId) throw new Error('OfficeDocumentUploadModal: catalogId required');
        const pending = this.remaining();
        if (!pending.length) return;
        if (this.abort.signal.aborted) this.abort = new AbortController();
        this.loading = true;
        try {
            for (const entry of pending) {
                await this.submitEntry(entry);
                if (!this.active() || this.abort.signal.aborted) return;
            }
            this.isDirty = this.entries.some(entry => entry.status !== 'done');
            if (!this.isDirty) {
                this.toast('document_upload_modal.upload_complete', { type: 'success', vars: { count: this.entries.length } });
                this.closeAfterSave();
            }
        } finally {
            this.loading = false;
            if (!this.active()) this.dismissStaleUpload();
        }
    }

    private dismissStaleUpload() {
        if (this.isConnected && !this.closing) {
            this.isDirty = false;
            void this.close();
        }
    }

    private transferring(): boolean {
        return this.loading && this.entries.some(entry => entry.status === 'uploading' && entry.percent < 100);
    }

    private readonly stopBatch = () => {
        if (!this.transferring() || this.abort.signal.aborted) return;
        this.abort.abort();
        this.requestUpdate();
    };

    protected override footerSubmit() {
        const pending = this.remaining();
        const failed = pending.some(entry => entry.status === 'failed');
        const label = this.loading ? this.t('document_upload_modal.saving')
            : failed ? this.t('document_upload_modal.retry', { count: pending.length })
            : pending.length > 1 ? this.t('document_upload_modal.submit_count', { count: pending.length })
            : this.t('document_upload_modal.submit');
        const action = { label, disabled: !pending.length };
        if (!this.transferring()) return action;
        const stopping = this.abort.signal.aborted;
        return {
            ...action,
            busyCancel: {
                label: stopping ? this.t('document_upload_modal.stopping') : this.t('document_upload_modal.stop'),
                disabled: stopping,
                run: this.stopBatch,
            },
        };
    }

    override renderHeader() {
        return this.t('document_upload_modal.header');
    }

    private statusLabel(entry: UploadEntry): string {
        switch (entry.status) {
            case 'stopped': return this.t('document_upload_modal.stopped');
            case 'pending': return this.t('document_upload_modal.pending');
            case 'uploading': return this.t('document_upload_modal.status_uploading', { percent: entry.percent });
            case 'registering': return this.t('document_upload_modal.registering');
            case 'done': return this.t('document_upload_modal.status_done');
            case 'unconfirmed': return this.t('document_upload_modal.unconfirmed');
            case 'failed':
                if (entry.registrationDenied) return this.t('document_upload_modal.registration_denied');
                return entry.fileId ? this.t('document_upload_modal.binding_failed') : this.t('document_upload_modal.status_failed');
        }
    }

    private renderEntry(entry: UploadEntry) {
        const failed = entry.status === 'failed' || entry.status === 'unconfirmed';
        const icon = failed ? 'alert-triangle' : entry.status === 'done' ? 'check' : 'hourglass-top';
        return html`
            <platform-file-card class=${entry.status} action="preview" .fileName=${entry.file.name}
                .mimeType=${entry.file.type} .fileSize=${entry.file.size}>
                ${entry.status !== 'done' && !this.loading ? html`
                    <button slot="actions" type="button" class="remove surface-action"
                        aria-label=${this.t('document_upload_modal.remove_file', { name: entry.file.name })}
                        @click=${() => this.removeEntry(entry)}>
                        <platform-icon name="close" size="16"></platform-icon>
                    </button>
                ` : nothing}
                ${entry.status !== 'pending' || this.loading ? html`
                    <div slot="status" class="status">
                        <span class="status-line"><platform-icon name=${icon} size="16"></platform-icon>
                            ${this.statusLabel(entry)}</span>
                        ${entry.status === 'uploading' ? renderProgress(entry.file.name, entry.percent)
                            : entry.status === 'registering' ? renderProgress(entry.file.name, null) : nothing}
                    </div>
                ` : nothing}
            </platform-file-card>
        `;
    }

    override renderBody() {
        const indexed = this.catalogs.items.some(item => item.catalog_id === this.catalogId && item.rag_index_enabled === true);
        const count = this.entries.length;
        const done = this.entries.filter(entry => entry.status === 'done').length;
        const failed = this.entries.filter(entry => entry.status === 'failed' || entry.status === 'unconfirmed').length;
        return html`
            <form class="form-grid" @submit=${this._onSubmit}>
                ${this.files.renderInput(this.loading)}
                ${this.files.renderButton({
                    compact: count > 0,
                    disabled: this.loading,
                    label: count ? this.t('document_upload_modal.add') : this.t('document_upload_modal.drop_here'),
                    hint: count ? undefined : this.t('document_upload_modal.drop_or_choose'),
                    queue: html`
                        <p class="summary ${failed ? 'error' : ''}" role="status" aria-atomic="true">
                            ${failed ? this.t('document_upload_modal.upload_partial', { done, failed })
                                : this.loading || done ? this.t('document_upload_modal.completed', { done, count })
                                : count ? this.t('document_upload_modal.files_count', { count }) : nothing}
                        </p>
                        ${count ? html`<div class="file-list">
                            ${repeat(this.entries, entry => entry.key, entry => this.renderEntry(entry))}
                        </div>` : nothing}
                    `,
                })}
                ${failed && !this.loading ? renderSupportLink(this.t('menu.support', null, 'platform'), {
                    className: 'btn btn-secondary', icon: 'help', topic: 'upload',
                }) : nothing}
                ${indexed ? html`<p class="index-cost">
                    <platform-price-chip action="indexing"></platform-price-chip>
                    ${this.t('document_upload_modal.index_cost')}
                </p>` : nothing}
            </form>
        `;
    }
}

customElements.define('office-document-upload-modal', OfficeDocumentUploadModal);
registerModalKind(OfficeDocumentUploadModal.modalKind, 'office-document-upload-modal');
