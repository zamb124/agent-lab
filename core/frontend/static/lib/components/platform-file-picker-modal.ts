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
    catalog_id?: unknown;
    title?: unknown;
    file_count?: unknown;
}

interface PickedFile {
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
    return isPlainRecord(value);
}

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
        onSelect: { attribute: false },
        _catalogId: { state: true },
        _catalogs: { state: true },
        _documents: { state: true },
        _searchQuery: { state: true },
        _searchResults: { state: true },
        _transfer: { state: true },
        _dragOver: { state: true },
        _error: { state: true },
    }
    declare acceptMimePrefix: string;
    declare uploadOpName: FactoryNameOfKind<'async-op'>;
    declare uploadSpec: string;
    declare catalogsOpName: FactoryNameOfKind<'async-op'> | null;
    declare documentsOpName: FactoryNameOfKind<'async-op'> | null;
    declare searchOpName: FactoryNameOfKind<'async-op'> | null;
    declare onSelect: ((file: PickedFile) => void) | null;
    declare _catalogId: string;
    declare _catalogs: FilePickerCatalog[];
    declare _documents: FilePickerItem[];
    declare _searchQuery: string;
    declare _searchResults: FilePickerItem[] | null;
    declare _transfer: AbortController | null;
    declare _dragOver: boolean;
    declare _error: string;

    private _catalogsOp: OpController | null;
    private _documentsOp: OpController | null;
    private _searchOp: OpController | null;
    private _uploadOp: OpController | null;
    private _localeSel: SelectController<string> | null;

    static override styles: CSSResultGroup = [
        PlatformModal.styles,
        css`
            .layout {
                display: grid;
                grid-template-columns: minmax(10rem, 14rem) minmax(0, 1fr);
                gap: var(--space-4);
                min-height: 22rem;
            }
            @media (max-width: 767px) {
                .layout {
                    grid-template-columns: 1fr;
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
            .catalog-btn:hover {
                background: var(--glass-tint-subtle);
            }
            .catalog-btn[data-active='true'] {
                background: var(--documents-selected-bg);
                border-color: var(--accent);
                color: var(--accent);
                font-weight: 600;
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
                --platform-button-icon-radius: var(--field-pill-radius);
            }
            .drop-zone {
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: var(--space-2);
                padding: var(--space-5);
                border: 2px dashed var(--glass-border-medium);
                border-radius: var(--radius-xl);
                background: var(--glass-solid-subtle);
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }
            .drop-zone:hover,
            .drop-zone[data-drag='true'] {
                border-color: var(--accent);
                background: var(--glass-solid-medium);
            }
            .drop-title {
                font-size: var(--text-sm);
                font-weight: 600;
                color: var(--text-primary);
            }
            .drop-hint {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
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
            input[type='file'] {
                display: none;
            }
        `,
    ];

    constructor() {
        super();
        this.size = 'xl';
        this.acceptMimePrefix = '';
        this.uploadOpName = 'platform/file_create';
        this.uploadSpec = '';
        this.catalogsOpName = null;
        this.documentsOpName = null;
        this.searchOpName = null;
        this.onSelect = null;
        this._catalogId = '';
        this._catalogs = [];
        this._documents = [];
        this._searchQuery = '';
        this._searchResults = null;
        this._transfer = null;
        this._dragOver = false;
        this._error = '';
        this._catalogsOp = null;
        this._documentsOp = null;
        this._searchOp = null;
        this._uploadOp = null;
        this._localeSel = null;
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.heading = this.t('file_picker.title');
        this._localeSel = this.select((state) => state.i18n.locale);
        this._ensureControllers();
        void this._loadCatalogs();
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

    override disconnectedCallback(): void {
        this._transfer?.abort();
        super.disconnectedCallback();
    }

    protected override update(changed: PropertyValues<this>): void {
        preserveFileEntryFocus(this.shadowRoot, () => super.update(changed));
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('open') && this.open) {
            this._error = '';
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
        if (this.catalogsOpName === null) {
            throw new Error('platform-file-picker: catalogsOpName required');
        }
        if (this.documentsOpName === null) {
            throw new Error('platform-file-picker: documentsOpName required');
        }
        if (this.searchOpName === null) {
            throw new Error('platform-file-picker: searchOpName required');
        }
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

    async _loadCatalogs(): Promise<void> {
        this._ensureControllers();
        const catalogsOp = this._catalogsOp;
        if (catalogsOp === null) {
            throw new Error('platform-file-picker: catalogs op required');
        }
        this._catalogs = requireItems(await catalogsOp.run({}), 'catalogs', isFilePickerCatalog);
        if (this._catalogId === '' && this._catalogs.length > 0) {
            const first = this._catalogs[0];
            if (first && typeof first.catalog_id === 'string') {
                await this._selectCatalog(first.catalog_id, true);
            }
        }
    }

    async _selectCatalog(catalogId: unknown, initial = false): Promise<void> {
        if (typeof catalogId !== 'string' || catalogId.length === 0) {
            throw new Error('platform-file-picker: catalogId required');
        }
        this._catalogId = catalogId;
        this._documents = [];
        if (!initial) {
            this._searchQuery = '';
            this._searchResults = null;
            this._error = '';
        }
        const documentsOp = this._documentsOp;
        if (documentsOp === null) {
            throw new Error('platform-file-picker: documents op required');
        }
        const result = await documentsOp.run({ catalog_ids: [catalogId] });
        if (this._catalogId !== catalogId || !this.open) return;
        this._documents = requireItems(result, 'documents', isFilePickerItem);
    }

    async _onSearchChange(event: CustomEvent<{ value?: unknown }>): Promise<void> {
        const value = event.detail && typeof event.detail.value === 'string'
            ? event.detail.value
            : '';
        this._searchQuery = value;
        this._error = '';
        if (value.trim() === '') {
            this._searchResults = null;
            return;
        }
        const searchOp = this._searchOp;
        if (searchOp === null) {
            throw new Error('platform-file-picker: search op required');
        }
        this._searchResults = [];
        const result = await searchOp.run({ q: value.trim() });
        if (this._searchQuery !== value || !this.open) return;
        if (result === null && searchOp.error) {
            this._error = searchOp.error;
            return;
        }
        this._searchResults = requireItems(result, 'search', isFilePickerItem);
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

    _pickLocalFile(): void {
        const input = this.renderRoot.querySelector('input[type="file"]');
        if (!(input instanceof HTMLInputElement)) {
            throw new Error('platform-file-picker: file input missing');
        }
        input.click();
    }

    async _uploadFile(file: unknown): Promise<void> {
        if (this._transfer !== null || !this.open) return;
        if (!(file instanceof File)) {
            throw new Error('platform-file-picker: File required');
        }
        if (this.acceptMimePrefix === 'image/' && !file.type.startsWith('image/')) {
            this._error = this.t('file_picker.error_not_image');
            return;
        }
        if (this.acceptMimePrefix === DATA_TABLE_CONTENT_TYPE && !_isSqliteLocalFile(file)) {
            this._error = this.t('file_picker.error_not_data_table');
            return;
        }
        const transfer = new AbortController();
        this._transfer = transfer;
        this._error = '';
        try {
            const uploadOp = this._uploadOp;
            if (uploadOp === null) {
                throw new Error('platform-file-picker: upload op required');
            }
            const result = await uploadOp.run({
                file,
                spec: this.uploadSpec,
                signal: transfer.signal,
            });
            if (transfer.signal.aborted || !this.open || !this.isConnected) return;
            if (result === null && uploadOp.error) {
                this._error = uploadOp.error;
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

    async _onLocalFileSelected(event: Event): Promise<void> {
        const input = event.target;
        if (!(input instanceof HTMLInputElement)) {
            throw new Error('platform-file-picker: file input required');
        }
        const file = input.files && input.files[0];
        input.value = '';
        if (!file) {
            return;
        }
        await this._uploadFile(file);
    }

    _onTransfer(event: DragEvent | ClipboardEvent): void {
        const transfer = event instanceof DragEvent ? event.dataTransfer : event.clipboardData;
        if (event instanceof DragEvent) this._dragOver = false;
        if (!transfer || !transfer.files.length) return;
        event.preventDefault();
        event.stopPropagation();
        const [file] = Array.from(transfer.files);
        if (!file || transfer.files.length !== 1) {
            this._error = this.t('file_picker.error_single_file');
            return;
        }
        void this._uploadFile(file);
    }

    _selectDocument(item: FilePickerItem): void {
        if (this._transfer !== null) return;
        if (!_fileMatchesAccept(item, this.acceptMimePrefix)) {
            this._error = this.t('file_picker.error_type_mismatch');
            return;
        }
        const picked = _pickedFromDocument(item);
        const onSelect = this.onSelect;
        if (onSelect === null) {
            throw new Error('platform-file-picker: onSelect required');
        }
        onSelect(picked);
        this.close();
    }

    override renderBody(): TemplateResult {
        const catalogs = Array.isArray(this._catalogs) ? this._catalogs : [];
        const docs = this._visibleDocuments();
        const searching = typeof this._searchQuery === 'string' && this._searchQuery.trim() !== '';

        return html`
            <div class="layout" @paste=${(event: ClipboardEvent) => this._onTransfer(event)}>
                <aside class="catalogs" aria-label=${this.t('file_picker.catalogs')}>
                    ${catalogs.length === 0
                        ? html`<div class="empty">${this.t('file_picker.no_catalogs')}</div>`
                        : repeat(catalogs, catalog => catalog.catalog_id, (catalog) => html`
                            <button
                                type="button"
                                class="catalog-btn"
                                data-active=${catalog.catalog_id === this._catalogId ? 'true' : 'false'}
                                @click=${() => void this._selectCatalog(catalog.catalog_id)}
                            >
                                <span>${catalog.title}</span>
                                <span class="catalog-count">${catalog.file_count}</span>
                            </button>
                        `)}
                </aside>
                <div class="main">
                    <div class="toolbar">
                        <platform-field
                            type="string"
                            mode="edit"
                            input-type="search"
                            .label=${this.t('file_picker.search_label')}
                            .placeholder=${this.t('file_picker.search_placeholder')}
                            .value=${this._searchQuery}
                            @change=${(event: CustomEvent<{ value?: unknown }>) => void this._onSearchChange(event)}
                        ></platform-field>
                        <platform-button
                            class="upload-btn"
                            variant="secondary"
                            icon-only
                            ?disabled=${this._transfer !== null}
                            title=${this.t('file_picker.upload')}
                            aria-label=${this.t('file_picker.upload')}
                            @click=${this._pickLocalFile}
                        >
                            <platform-icon name="upload" size="22"></platform-icon>
                        </platform-button>
                    </div>

                    <div
                        class="drop-zone"
                        data-drag=${this._dragOver ? 'true' : 'false'}
                        @click=${this._pickLocalFile}
                        @dragover=${(event: DragEvent) => {
                            event.preventDefault();
                            this._dragOver = true;
                        }}
                        @dragleave=${() => { this._dragOver = false; }}
                        @drop=${(event: DragEvent) => this._onTransfer(event)}
                    >
                        <platform-icon name="upload" size="28"></platform-icon>
                        <div class="drop-title">
                            ${this._transfer !== null
                                ? this.t('file_picker.uploading')
                                : this.t('file_picker.drop_title')}
                        </div>
                        <div class="drop-hint">${this.t('file_picker.drop_hint')}</div>
                    </div>

                    ${this._error
                        ? html`<div class="error" role="alert">${this._error}</div>`
                        : nothing}

                    ${this._documentsOp && this._documentsOp.busy && !searching
                        ? html`<div class="status">${this.t('file_picker.loading')}</div>`
                        : nothing}

                    ${docs.length === 0
                        ? html`<div class="empty">${this.t('file_picker.empty')}</div>`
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
            <input
                type="file"
                accept=${this._acceptAttr()}
                @change=${(event: Event) => {
                    event.stopPropagation();
                    void this._onLocalFileSelected(event);
                }}
            />
        `;
    }

    override renderFooter(): TemplateResult {
        return html`
            <platform-button variant="ghost" @click=${() => this.close()}>
                ${this.t('file_picker.cancel')}
            </platform-button>
        `;
    }
}

customElements.define('platform-file-picker-modal', PlatformFilePickerModal);
registerModalKind(PlatformFilePickerModal.modalKind, 'platform-file-picker-modal');
