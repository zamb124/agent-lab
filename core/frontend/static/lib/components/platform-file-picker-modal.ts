/**
 * platform.file_picker — выбор файла из Documents или загрузка нового.
 *
 * Props:
 *   acceptMimePrefix — 'image/' | 'application/vnd.sqlite3' | '' (все типы)
 *   uploadOpName, uploadSpec — platform/file_create
 *   catalogsOpName, documentsOpName, searchOpName — browse ops хоста
 *   onSelect(file) — { file_id, original_name, content_type, file_size, file_category?, is_public? }
 */

import { html, css, nothing } from 'lit';
import { fileDropZoneStyles, FileDropZone } from './file-drop-zone.js';
import { preserveFileEntryFocus } from './file-entry.js';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformModal } from './glass-modal.js';
import { registerModalKind } from '../utils/modal-registry.js';
import { formatPlatformDateTime } from '../utils/format-platform-date.js';
import './platform-icon.js';
import './platform-button.js';
import './platform-file-card.js';
import './fields/platform-field.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import type { OpController } from '../base/use-resource.js';
import { isPlainRecord } from '../events/payload.js';
import type { FactoryNameOfKind } from '../events/factory-registry.js';
import type { SelectController } from '../events/select-controller.js';

interface FilePickerItem {
    file_id?: unknown;
    title?: unknown;
    content_type?: unknown;
    file_size?: unknown;
    file_category?: unknown;
    is_public?: unknown;
    updated_at?: unknown;
}

interface FilePickerCatalog {
    catalog_id: string;
    title?: unknown;
    file_count?: unknown;
}

export interface PickedFile {
    file_id: string;
    original_name: string;
    content_type: string;
    file_size: number;
    file_category: string;
    is_public?: boolean;
}

const IMAGE_CATEGORY = 'image';
const DATA_TABLE_CATEGORY = 'data_table';
const DATA_TABLE_CONTENT_TYPE = 'application/vnd.sqlite3';
const DATA_TABLE_CONTENT_TYPE_ALIAS = 'application/x-sqlite3';

function _asNonEmptyString(value: unknown): string {
    return typeof value === 'string' && value.length > 0 ? value : '';
}

function isFilePickerItem(value: unknown): value is FilePickerItem {
    return isPlainRecord(value);
}

function isFilePickerCatalog(value: unknown): value is FilePickerCatalog {
    return isPlainRecord(value) && typeof value.catalog_id === 'string' && value.catalog_id.length > 0;
}

type PickerSource = 'catalogs' | 'documents' | 'search';

function requireItems<T>(result: unknown, label: string, isItem: (value: unknown) => value is T): T[] {
    if (!isPlainRecord(result) || !Array.isArray(result.items)) {
        throw new Error(`platform-file-picker: ${label}.items required`);
    }
    const items: T[] = [];
    for (const item of result.items) {
        if (!isItem(item)) {
            throw new Error(`platform-file-picker: ${label} item must be an object`);
        }
        items.push(item);
    }
    return items;
}

function _fileMatchesAccept(item: FilePickerItem, acceptMimePrefix: unknown): boolean {
    if (typeof acceptMimePrefix !== 'string' || acceptMimePrefix.length === 0) {
        return true;
    }
    if (acceptMimePrefix === 'image/') {
        return item.file_category === IMAGE_CATEGORY
            || (typeof item.content_type === 'string' && item.content_type.startsWith('image/'));
    }
    if (acceptMimePrefix === DATA_TABLE_CONTENT_TYPE) {
        return item.file_category === DATA_TABLE_CATEGORY
            || item.content_type === DATA_TABLE_CONTENT_TYPE
            || item.content_type === DATA_TABLE_CONTENT_TYPE_ALIAS;
    }
    if (typeof item.content_type === 'string' && item.content_type.startsWith(acceptMimePrefix)) {
        return true;
    }
    return false;
}

function _isSqliteLocalFile(file: File): boolean {
    const name = typeof file.name === 'string' ? file.name.toLowerCase() : '';
    return file.type === DATA_TABLE_CONTENT_TYPE
        || file.type === DATA_TABLE_CONTENT_TYPE_ALIAS
        || name.endsWith('.sqlite')
        || name.endsWith('.db');
}

function _optionalIsPublic(source: FilePickerItem): boolean | undefined {
    if (!Object.prototype.hasOwnProperty.call(source, 'is_public')) {
        return undefined;
    }
    if (typeof source.is_public !== 'boolean') {
        throw new Error('platform-file-picker: is_public must be boolean when present');
    }
    return source.is_public;
}

function _pickedFromDocument(item: FilePickerItem): PickedFile {
    const fileId = _asNonEmptyString(item.file_id);
    if (fileId === '') {
        throw new Error('platform-file-picker: document.file_id required');
    }
    const title = _asNonEmptyString(item.title);
    const contentType = typeof item.content_type === 'string' ? item.content_type : '';
    const fileCategory = typeof item.file_category === 'string' ? item.file_category : '';
    const fileSize = typeof item.file_size === 'number' ? item.file_size : 0;
    const picked: PickedFile = {
        file_id: fileId,
        original_name: title !== '' ? title : fileId,
        content_type: contentType,
        file_size: fileSize,
        file_category: fileCategory,
    };
    const isPublic = _optionalIsPublic(item);
    if (isPublic !== undefined) {
        picked.is_public = isPublic;
    }
    return picked;
}

function _pickedFromUpload(result: Record<string, unknown> | null | undefined): PickedFile {
    if (!result || typeof result !== 'object') {
        throw new Error('platform-file-picker: upload result required');
    }
    const fileId = _asNonEmptyString(result.file_id);
    if (fileId === '') {
        throw new Error('platform-file-picker: upload result.file_id required');
    }
    const originalName = _asNonEmptyString(result.original_name);
    if (originalName === '') {
        throw new Error('platform-file-picker: upload result.original_name required');
    }
    const contentType = _asNonEmptyString(result.content_type);
    if (contentType === '') {
        throw new Error('platform-file-picker: upload result.content_type required');
    }
    if (typeof result.file_size !== 'number') {
        throw new Error('platform-file-picker: upload result.file_size required');
    }
    if (typeof result.is_public !== 'boolean') {
        throw new Error('platform-file-picker: upload result.is_public required');
    }
    return {
        file_id: fileId,
        original_name: originalName,
        content_type: contentType,
        file_size: result.file_size,
        file_category: contentType.startsWith('image/')
            ? IMAGE_CATEGORY
            : (contentType === DATA_TABLE_CONTENT_TYPE || contentType === DATA_TABLE_CONTENT_TYPE_ALIAS
                ? DATA_TABLE_CATEGORY
                : ''),
        is_public: result.is_public,
    };
}

export class PlatformFilePickerModal extends PlatformModal {
    static modalKind = 'platform.file_picker';
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        ...PlatformModal.properties,
        acceptMimePrefix: { type: String, attribute: 'accept-mime-prefix' },
        uploadOpName: { type: String, attribute: 'upload-op-name' },
        uploadSpec: { type: String, attribute: 'upload-spec' },
        catalogsOpName: { type: String, attribute: 'catalogs-op-name' },
        documentsOpName: { type: String, attribute: 'documents-op-name' },
        searchOpName: { type: String, attribute: 'search-op-name' },
        copyDestination: { attribute: false },
        destinationSignal: { attribute: false },
        _pendingCopy: { state: true },
        onSelect: { attribute: false },
        _catalogId: { state: true },
        _catalogs: { state: true },
        _documents: { state: true },
        _searchQuery: { state: true },
        _searchResults: { state: true },
        _transfer: { state: true },
        _error: { state: true },
    }
    declare acceptMimePrefix: string;
    declare uploadOpName: FactoryNameOfKind<'async-op'>;
    declare uploadSpec: string;
    declare catalogsOpName: FactoryNameOfKind<'async-op'>;
    declare documentsOpName: FactoryNameOfKind<'async-op'>;
    declare searchOpName: FactoryNameOfKind<'async-op'>;
    declare copyDestination: string;
    declare destinationSignal?: AbortSignal;
    declare _pendingCopy: PickedFile | null;
    declare onSelect: ((file: PickedFile) => void) | null;
    declare _catalogId: string;
    declare _catalogs: FilePickerCatalog[];
    declare _documents: FilePickerItem[];
    declare _searchQuery: string;
    declare _searchResults: FilePickerItem[] | null;
    declare _transfer: AbortController | null;
    private readonly files = new FileDropZone({
        onFile: file => this._uploadFile(file),
        onMultiple: () => { this._error = () => this.t('file_picker.error_single_file'); },
    });
    declare _error: (() => string) | null;

    private readonly reads = new Map<PickerSource, Promise<unknown> | 'failed'>();
    private _catalogsOp: OpController | null;
    private _documentsOp: OpController | null;
    private _searchOp: OpController | null;
    private _uploadOp: OpController | null;
    private _localeSel: SelectController<string> | null;

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        fileDropZoneStyles,
        css`
            .copy-preview {
                display: grid;
                gap: var(--space-3);
                overflow-wrap: anywhere;
                padding: var(--space-3);
                border-radius: var(--radius-lg);
                background: var(--glass-tint-medium);
            }
            .copy-preview p { margin: 0; color: var(--text-secondary); }
            .layout {
                display: grid;
                grid-template-columns: minmax(10rem, 14rem) minmax(0, 1fr);
                gap: var(--space-4);
                min-height: 22rem;
            }
            @media (max-width: 767px) {
                .layout {
                    grid-template-columns: minmax(0, 1fr);
                }
            }
            .catalogs {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                max-height: 28rem;
                overflow-y: auto;
                padding-right: var(--space-1);
            }
            .catalog-btn {
                min-height: var(--control-height-compact);
                flex: none;
                overflow-wrap: anywhere;
                transition: var(--motion-transition-colors);
                --_surface-hover: var(--glass-tint-medium);
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                width: 100%;
                padding: var(--space-2) var(--space-3);
                border: 1px solid transparent;
                border-radius: var(--radius-md);
                background: transparent;
                color: var(--text-primary);
                font: inherit;
                font-size: var(--text-sm);
                text-align: left;
                cursor: pointer;
            }
            .catalog-btn[aria-pressed='true'] {
                box-shadow: var(--platform-btn-edge);
                background: var(--accent-subtle);
                border-color: var(--accent);
                color: var(--accent);
                font-weight: var(--font-semibold);
            }
            .catalog-count {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }
            .main {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                min-width: 0;
            }
            .toolbar {
                display: flex;
                flex-wrap: nowrap;
                align-items: stretch;
                gap: var(--space-2);
            }
            .toolbar platform-field {
                flex: 1 1 auto;
                min-width: 0;
            }
            .toolbar .upload-btn {
                flex: 0 0 auto;
                align-self: stretch;
                --platform-button-icon-size: calc(
                    (var(--field-pill-padding-y) * 2)
                    + (var(--field-pill-label-size) * var(--field-pill-label-line))
                    + var(--field-pill-gap)
                    + (var(--field-pill-input-size) * var(--field-pill-input-line))
                );
                --platform-button-icon-radius: var(--radius-full);
            }
            .grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(9.5rem, 1fr));
                gap: var(--space-3);
                max-height: 18rem;
                overflow-y: auto;
                padding: var(--space-1);
            }
            .empty,
            .status,
            .error {
                font-size: var(--text-sm);
                color: var(--text-secondary);
                padding: var(--space-3) 0;
            }
            .error {
                color: var(--error);
            }
        `,
    ];

    constructor() {
        super();
        this.size = 'xl';
        this.acceptMimePrefix = '';
        this.uploadOpName = 'platform/file_create';
        this.uploadSpec = '';
        this.catalogsOpName = 'office/catalogs_list';
        this.documentsOpName = 'office/documents_list';
        this.searchOpName = 'office/documents_search';
        this.copyDestination = '';
        this._pendingCopy = null;
        this.onSelect = null;
        this._catalogId = '';
        this._catalogs = [];
        this._documents = [];
        this._searchQuery = '';
        this._searchResults = null;
        this._transfer = null;
        this._error = null;
        this._catalogsOp = null;
        this._documentsOp = null;
        this._searchOp = null;
        this._uploadOp = null;
        this._localeSel = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.heading = this.t('file_picker.title');
        this.destinationSignal?.addEventListener('abort', this._leaveDestination, { once: true });
        this._localeSel = this.select((state) => state.i18n.locale);
        this._ensureControllers();
    }

    _formatDate(iso: unknown): string {
        if (typeof iso !== 'string' || iso.length === 0) {
            return '';
        }
        const locale = this._localeSel ? this._localeSel.value : '';
        if (typeof locale !== 'string' || locale.length === 0) {
            throw new Error('platform-file-picker: i18n locale required');
        }
        return formatPlatformDateTime(iso, locale);
    }

    override requestPlatformClose(): Promise<void> {
        this._transfer?.abort();
        return super.requestPlatformClose();
    }

    private readonly _leaveDestination = () => {
        this._transfer?.abort();
        this.close();
    };

    override disconnectedCallback(): void {
        this.destinationSignal?.removeEventListener('abort', this._leaveDestination);
        this._transfer?.abort();
        super.disconnectedCallback();
    }

    protected override update(changed: PropertyValues<this>): void {
        preserveFileEntryFocus(this.shadowRoot, () => super.update(changed));
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('open')) {
            this._pendingCopy = null;
            this.reads.clear();
            this._catalogs = [];
            this._documents = [];
            this._error = null;
            this._searchQuery = '';
            this._searchResults = null;
            this._catalogId = '';
        }
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        if (changed.has('open') && this.open) {
            queueMicrotask(() => {
                if (this.open) {
                    this._ensureControllers();
                    void this._loadCatalogs();
                }
            });
        }
    }

    _requireOpName(name: FactoryNameOfKind<'async-op'> | null, label: string): FactoryNameOfKind<'async-op'> {
        if (name === null) {
            throw new Error(`platform-file-picker: ${label} required`);
        }
        return name;
    }

    _ensureControllers(): void {
        if (typeof this.uploadOpName !== 'string' || this.uploadOpName.length === 0) {
            throw new Error('platform-file-picker: uploadOpName required');
        }
        if (typeof this.uploadSpec !== 'string' || this.uploadSpec.length === 0) {
            throw new Error('platform-file-picker: uploadSpec required');
        }
        if (typeof this.onSelect !== 'function') {
            throw new Error('platform-file-picker: onSelect required');
        }
        if (!this._catalogsOp) {
            this._catalogsOp = this.useOp(this._requireOpName(this.catalogsOpName, 'catalogsOpName'));
        }
        if (!this._documentsOp) {
            this._documentsOp = this.useOp(this._requireOpName(this.documentsOpName, 'documentsOpName'));
        }
        if (!this._searchOp) {
            this._searchOp = this.useOp(this._requireOpName(this.searchOpName, 'searchOpName'));
        }
        if (!this._uploadOp) {
            this._uploadOp = this.useOp(this.uploadOpName);
        }
    }

    // Only the last read in this dialog may populate its source, even on A → B → A.
    private async read<T>(
        source: PickerSource, op: OpController | null, payload: unknown,
        isItem: (value: unknown) => value is T, apply: (items: T[]) => void,
    ): Promise<void> {
        if (!op) throw new Error(`platform-file-picker: ${source} op required`);
        const request = op.run(payload);
        this.reads.set(source, request);
        this.requestUpdate();
        const result = await request;
        if (!this.open || !this.isConnected || this.reads.get(source) !== request) return;
        if (result === null) {
            this.reads.set(source, 'failed');
        } else {
            this.reads.delete(source);
            apply(requireItems(result, source, isItem));
        }
        this.requestUpdate();
    }

    private _loadCatalogs() {
        return this.read('catalogs', this._catalogsOp, {}, isFilePickerCatalog, items => {
            this._catalogs = items;
            const first = items[0];
            if (first && !this._catalogId) void this._selectCatalog(first.catalog_id, true);
        });
    }

    private _selectCatalog(catalogId: string, initial = false) {
        this._catalogId = catalogId;
        this._documents = [];
        if (!initial) {
            this.reads.delete('search');
            this._searchQuery = '';
            this._searchResults = null;
            this._error = null;
        }
        return this.read('documents', this._documentsOp, { catalog_ids: [catalogId] }, isFilePickerItem,
            items => { this._documents = items; });
    }

    private search(value: string) {
        this._searchQuery = value;
        this._error = null;
        if (!value.trim()) {
            this.reads.delete('search');
            this._searchResults = null;
            return;
        }
        this._searchResults = [];
        return this.read('search', this._searchOp, { q: value.trim() }, isFilePickerItem,
            items => { this._searchResults = items; });
    }

    private retry(source: PickerSource) {
        if (source === 'catalogs') return this._loadCatalogs();
        if (source === 'documents') return this._selectCatalog(this._catalogId);
        return this.search(this._searchQuery);
    }

    _visibleDocuments(): FilePickerItem[] {
        const source: FilePickerItem[] = this._searchResults || this._documents;
        return source.filter((item) => _fileMatchesAccept(item, this.acceptMimePrefix));
    }

    _acceptAttr(): string {
        if (this.acceptMimePrefix === 'image/') {
            return 'image/*';
        }
        if (this.acceptMimePrefix === DATA_TABLE_CONTENT_TYPE) {
            return '.sqlite,.db,application/vnd.sqlite3,application/x-sqlite3';
        }
        return '*/*';
    }

    async _uploadFile(file: unknown): Promise<void> {
        if (this._transfer !== null || !this.open) return;
        if (!(file instanceof File)) {
            throw new Error('platform-file-picker: File required');
        }
        if (this.acceptMimePrefix === 'image/' && !file.type.startsWith('image/')) {
            this._error = () => this.t('file_picker.error_not_image');
            return;
        }
        if (this.acceptMimePrefix === DATA_TABLE_CONTENT_TYPE && !_isSqliteLocalFile(file)) {
            this._error = () => this.t('file_picker.error_not_data_table');
            return;
        }
        await this._transferFile({file});
    }

    private async _transferFile(source: {file: File} | {officeDocument: PickedFile}): Promise<void> {
        if (this._transfer || !this.open || this.destinationSignal?.aborted) return;
        const transfer = new AbortController();
        this._transfer = transfer;
        this._error = null;
        try {
            const uploadOp = this._uploadOp;
            if (uploadOp === null) {
                throw new Error('platform-file-picker: upload op required');
            }
            const result = await uploadOp.run({
                ...source,
                spec: this.uploadSpec,
                signal: transfer.signal,
            });
            if (transfer.signal.aborted || !this.open || !this.isConnected) return;
            if (result === null) {
                this._error = () => this.t('file_picker.upload_failed');
                return;
            }
            if (result !== null && result !== undefined && !isPlainRecord(result)) {
                throw new Error('platform-file-picker: upload result must be an object');
            }
            const picked = _pickedFromUpload(result === undefined ? null : result);
            const onSelect = this.onSelect;
            if (onSelect === null) {
                throw new Error('platform-file-picker: onSelect required');
            }
            onSelect(picked);
            this.close();
        } finally {
            this._transfer = null;
        }
    }

    _selectDocument(item: FilePickerItem): void {
        if (!this.open || !this.isConnected || this._transfer !== null) return;
        if (!(this._searchResults ?? this._documents).includes(item)) return;
        if (!_fileMatchesAccept(item, this.acceptMimePrefix)) {
            this._error = () => this.t('file_picker.error_type_mismatch');
            return;
        }
        const picked = _pickedFromDocument(item);
        if (this.copyDestination) {
            this._pendingCopy = picked;
            this._error = null;
            return;
        }
        const onSelect = this.onSelect;
        if (onSelect === null) {
            throw new Error('platform-file-picker: onSelect required');
        }
        onSelect(picked);
        this.close();
    }

    override renderBody(): TemplateResult {
        const doc = this._pendingCopy;
        if (doc) return html`
            <section class="copy-preview" aria-live="polite">
                <strong>${doc.original_name}</strong>
                <p>${this.t('file_picker.copy_notice', { destination: this.copyDestination })}</p>
                <platform-button variant="ghost" ?disabled=${!!this._transfer}
                    @click=${() => this.openFile(doc.file_id, { source: 'office' })}>
                    ${this.t('file_picker.preview')}
                </platform-button>
                ${this._error ? html`<div role="alert">${this._error()}</div>` : nothing}
            </section>`;
        const catalogs = Array.isArray(this._catalogs) ? this._catalogs : [];
        const docs = this._visibleDocuments();
        const source = this._searchResults !== null ? 'search' : this._catalogId ? 'documents' : 'catalogs';
        const state = this.reads.get(source);

        return html`
            <div class="layout" @paste=${this.files.paste}>
                <aside class="catalogs" aria-label=${this.t('file_picker.catalogs')}>
                    ${catalogs.length === 0
                        ? this.reads.has('catalogs') ? nothing : html`<div class="empty">${this.t('file_picker.no_catalogs')}</div>`
                        : repeat(catalogs, catalog => catalog.catalog_id, (catalog) => html`
                            <button
                                type="button"
                                class="catalog-btn surface-action"
                                aria-pressed=${catalog.catalog_id === this._catalogId ? 'true' : 'false'}
                                @click=${() => void this._selectCatalog(catalog.catalog_id)}
                            >
                                <span>${catalog.title}</span>
                                <span class="catalog-count">${catalog.file_count}</span>
                            </button>
                        `)}
                </aside>
                <div class="main">
                    <div class="toolbar">
                        <platform-field toolbar
                            type="string"
                            mode="edit"
                            input-type="search"
                            .label=${this.t('file_picker.search_label')}
                            .placeholder=${this.t('file_picker.search_placeholder')}
                            .value=${this._searchQuery}
                            @change=${(event: CustomEvent<{ value: string }>) => void this.search(event.detail.value)}
                        ></platform-field>
                        <platform-button toolbar
                            class="upload-btn"
                            variant="secondary"
                            icon-only
                            ?disabled=${this._transfer !== null}
                            title=${this.t('file_picker.upload')}
                            aria-label=${this.t('file_picker.upload')}
                            @click=${this.files.open}
                        >
                            <platform-icon name="upload" size="22"></platform-icon>
                        </platform-button>
                    </div>

                    ${this.files.renderButton({
                        label: this._transfer ? this.t('file_picker.uploading') : this.t('file_picker.drop_title'),
                        hint: this._transfer ? undefined : this.t('file_picker.drop_hint'),
                        disabled: this._transfer !== null,
                    })}

                    ${this._error
                        ? html`<div class="error" role="alert">${this._error()}</div>`
                        : nothing}

                    ${state === 'failed' ? html`
                        <div class="error" role="alert">${this.t('file_picker.load_failed')}</div>
                        <platform-button class="retry" variant="secondary"
                            @click=${() => this.retry(source)}>${this.t('file_picker.retry')}</platform-button>
                    ` : state ? html`<div class="status" role="status">${this.t('file_picker.loading')}</div>`
                        : docs.length === 0 ? html`<div class="empty">${this.t('file_picker.empty')}</div>`
                        : html`
                            <div class="grid">
                                ${repeat(docs, item => item.file_id, (item) => html`
                                    <platform-file-card
                                        .fileName=${item.title}
                                        .mimeType=${_asNonEmptyString(item.content_type)}
                                        .fileSize=${item.file_size}
                                        .dateLabel=${this._formatDate(
                                            typeof item.updated_at === 'string' ? item.updated_at : '',
                                        )}
                                        .itemKey=${item.file_id}
                                        @open=${() => this._selectDocument(item)}
                                    ></platform-file-card>
                                `)}
                            </div>
                        `}
                </div>
            </div>
            ${this.files.renderInput(this._transfer !== null, this._acceptAttr())}
        `;
    }

    override renderFooter(): TemplateResult {
        const doc = this._pendingCopy;
        if (doc) return html`
            <platform-button variant="ghost" @click=${() => {
                if (this._transfer) this._leaveDestination();
                else { this._pendingCopy = null; this._error = null; }
            }}>${this.t(this._transfer ? 'file_picker.cancel' : 'file_picker.back')}</platform-button>
            <platform-button class="confirm-copy" variant="primary" ?disabled=${!!this._transfer}
                @click=${() => this._transferFile({officeDocument: doc})}>
                ${this.t(this._transfer ? 'file_picker.uploading' : 'file_picker.attach_copy')}
            </platform-button>`;
        return html`
            <platform-button variant="ghost" @click=${() => this.close()}>
                ${this.t('file_picker.cancel')}
            </platform-button>
        `;
    }
}

customElements.define('platform-file-picker-modal', PlatformFilePickerModal);
registerModalKind(PlatformFilePickerModal.modalKind, 'platform-file-picker-modal');
