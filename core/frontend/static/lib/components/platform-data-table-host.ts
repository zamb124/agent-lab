/**
 * platform-data-table-host — native Lit grid for FileCategory.DATA_TABLE (.sqlite).
 * Rows come from office paging API; SQLite is never loaded in the browser.
 */
import { utcInstant } from '../utils/instant.js';
import { repeat } from 'lit/directives/repeat.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { ChangedEntries, changeHighlight } from '../platform-element/change-highlight.js';
import { changeStyles } from '../styles/shared/records.styles.js';
import { changedOfficeEntry } from '../events/office-entry.js';
import { PlatformElement } from '../platform-element/index.js';
import { isPlainRecord } from '../events/payload.js';
import { companyNamespaceHeader } from '../utils/platform-namespace-header.js';
import type { DocumentClient } from '../utils/document-client.js';
import { httpRequest } from '../events/http.js';
import type { HttpRequestSpec } from '../events/http.js';
import { hasPlatformBus } from '../events/bus-singleton.js';
import './fields/platform-field.js';
import './platform-button.js';
import './platform-icon.js';

const COLUMN_TYPES = ['text', 'integer', 'real', 'boolean', 'datetime', 'json', 'file_ref'];
const DEFAULT_PAGE_SIZE = 50;

interface DataTableColumnSpec {
    name: string;
    column_type?: string;
    not_null?: boolean;
}

interface DataTableSpec {
    name: string;
    columns: DataTableColumnSpec[];
    row_count?: number;
}

interface DataTableSchemaSnapshot {
    tables?: DataTableSpec[];
}

interface DataTableRow {
    row_id?: string | number;
    values?: Record<string, unknown>;
}

interface EditingCell {
    rowId: string | number;
    column: string;
    draft: string;
    selectAll: boolean;
}

type RowId = string | number;

function requireRowId(rowId: string | number | undefined): RowId {
    if (typeof rowId === 'string' && rowId.length > 0) return rowId;
    if (typeof rowId === 'number' && Number.isFinite(rowId)) return rowId;
    throw new Error('platform-data-table-host: row_id required');
}

function requireRecord(value: unknown, label: string): Record<string, unknown> {
    if (!isPlainRecord(value)) {
        throw new Error(`platform-data-table-host: ${label} required`);
    }
    return value;
}

function isSchemaSnapshot(value: unknown): value is DataTableSchemaSnapshot {
    if (!isPlainRecord(value)) return false;
    if (value.tables === undefined) return true;
    if (!Array.isArray(value.tables)) return false;
    return value.tables.every((table) => (
        isPlainRecord(table)
        && typeof table.name === 'string'
        && table.name.length > 0
        && Array.isArray(table.columns)
    ));
}

function isDataTableRow(value: unknown): value is DataTableRow {
    if (!isPlainRecord(value)) return false;
    if (value.row_id !== undefined && typeof value.row_id !== 'string' && typeof value.row_id !== 'number') {
        return false;
    }
    if (value.values !== undefined && !isPlainRecord(value.values)) return false;
    return true;
}

function dataTableRows(items: readonly unknown[]): DataTableRow[] {
    return items.map((item, index) => {
        if (!isDataTableRow(item)) {
            throw new Error(`platform-data-table-host: rows[${index}] must be an object`);
        }
        return item;
    });
}

function rowsPage(value: unknown): { items: DataTableRow[]; nextCursor: string | null; hasMore: boolean } {
    if (!isPlainRecord(value) || !Array.isArray(value.items)) {
        throw new Error('platform-data-table-host: rows page.items required');
    }
    return {
        items: dataTableRows(value.items),
        nextCursor: typeof value.next_cursor === 'string' ? value.next_cursor : null,
        hasMore: value.has_more === true,
    };
}

function inputValue(event: Event): string {
    const target = event.target;
    if (!(target instanceof HTMLInputElement)) {
        throw new Error('platform-data-table-host: text input required');
    }
    return target.value;
}

function httpMethod(value: string): NonNullable<HttpRequestSpec['method']> {
    if (value === 'GET' || value === 'POST' || value === 'PUT' || value === 'PATCH' || value === 'DELETE') {
        return value;
    }
    throw new Error(`platform-data-table-host: unsupported method ${value}`);
}

function handlerPayload(openConfig: unknown): Record<string, unknown> {
    const config = requireRecord(openConfig, 'openConfig');
    if (config.handler !== 'data_table') {
        throw new Error('platform-data-table-host: handler must be data_table');
    }
    return requireRecord(config.data_table, 'data_table payload');
}

function requireUrl(value: unknown, label: string): string {
    if (typeof value !== 'string' || value.length === 0) {
        throw new Error(`platform-data-table-host: ${label} required`);
    }
    return value;
}

export class PlatformDataTableHost extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        openConfig: { type: Object, attribute: false },
        fileId: { type: String, attribute: 'file-id' },
        tableName: { type: String, attribute: 'table-name' },
        viewMode: { type: String, attribute: 'view-mode' },
        pageSize: { type: Number, attribute: 'page-size' },
        interaction: { type: String },
        chrome: { type: Object, attribute: false },
        suspended: { type: Boolean, reflect: true },
        _schema: { state: true },
        _rows: { state: true },
        _nextCursor: { state: true },
        _hasMore: { state: true },
        _loading: { state: true },
        _error: { state: true },
        _columnFilters: { state: true },
        _draftColumnName: { state: true },
        _draftColumnType: { state: true },
        _draftTableName: { state: true },
        _showAddColumn: { state: true },
        _showAddTable: { state: true },
        _editing: { state: true },
        _formError: { state: true },
        _deletingRowId: { state: true },
        _exporting: { state: true },
    };
    declare openConfig: Record<string, unknown> | null;
    declare fileId: string;
    declare tableName: string;
    declare viewMode: string;
    declare pageSize: number;
    declare interaction: string;
    declare documents?: DocumentClient;
    declare chrome: Record<string, unknown> | null;
    declare suspended: boolean;
    declare _schema: DataTableSchemaSnapshot | null;
    declare _rows: DataTableRow[];
    declare _nextCursor: string | null;
    declare _hasMore: boolean;
    declare _loading: boolean;
    declare _error: string;
    declare _columnFilters: Record<string, string>;
    declare _draftColumnName: string;
    declare _draftColumnType: string;
    declare _draftTableName: string;
    declare _showAddColumn: boolean;
    declare _showAddTable: boolean;
    declare _editing: EditingCell | null;
    declare _formError: string;
    declare _deletingRowId: RowId | null;
    declare _exporting: string;

    private _rowsBaseUrl: string;
    private _mutateBaseUrl: string;
    private _bootstrappedFileId: string;
    private _filterTimer: number | null;
    private _rowsRequest = 0;
    private readonly changes = new ChangedEntries(this);
    private readonly columnsChanged = new ChangedEntries(this);
    private readonly activeCompany = this.select(s => s.auth.user?.company_id);
    private refreshPending = false;
    private refreshing = false;
    private schemaRequest = 0;
    private _ignoreBlurCommit: boolean;
    private _editDraft: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        changeStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                flex: 1;
                min-width: 0;
                min-height: 0;
                width: 100%;
                height: 100%;
                background: var(--bg-primary);
                color: var(--text-primary);
            }
            .status, .error {
                padding: var(--space-4);
                font-size: var(--text-sm);
            }
            .error { color: var(--error); }
            .toolbar {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
                align-items: center;
                justify-content: space-between;
                padding: var(--space-2) var(--space-3);
                border-bottom: 1px solid var(--border-subtle);
                background: var(--bg-secondary);
                min-width: 0;
            }
            .toolbar-start, .toolbar-end, .toolbar-group {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
                align-items: center;
                min-width: 0;
            }
            .toolbar-end {
                margin-left: auto;
            }
            .table-tab.is-active {
                color: var(--accent);
                background: var(--accent-subtle);
                box-shadow: inset 0 0 0 1px var(--border-subtle);
            }
            .toolbar-sep {
                width: 1px;
                height: 1.25rem;
                background: var(--border-subtle);
                flex: 0 0 1px;
            }
            .form-error.banner {
                margin: 0;
                padding: var(--space-2) var(--space-3);
                border-bottom: 1px solid var(--error-border);
                background: var(--error-bg);
                color: var(--error);
                font-size: var(--text-sm);
            }
            .grid-wrap {
                flex: 1;
                min-height: 0;
                overflow: auto;
                background: var(--bg-primary);
            }
            table {
                width: 100%;
                border-collapse: separate;
                border-spacing: 0;
                font-size: var(--text-sm);
                table-layout: auto;
            }
            th, td {
                border-bottom: 1px solid var(--border-subtle);
                border-right: 1px solid var(--border-subtle);
                padding: 0.4rem 0.65rem;
                text-align: left;
                vertical-align: middle;
                min-width: 8rem;
            }
            th:last-child, td:last-child {
                border-right: none;
            }
            th {
                position: sticky;
                top: 0;
                background: var(--bg-elevated);
                z-index: 1;
                font-weight: var(--font-semibold);
                color: var(--text-secondary);
                box-shadow: 0 1px 0 var(--border-subtle);
            }
            tbody tr:nth-child(even) td {
                background: var(--bg-secondary);
            }
            @media (hover: hover) and (pointer: fine) {
                tbody tr:hover td { background: var(--glass-tint-medium); }
                td.cell-editable:hover {
                    outline: 1px solid var(--accent);
                    outline-offset: -1px;
                }
            }
            th.sys, td.sys {
                color: var(--text-tertiary);
                font-variant-numeric: tabular-nums;
                min-width: 4.5rem;
                width: 4.5rem;
            }
            th.row-actions, td.row-actions {
                min-width: 2.75rem;
                width: 2.75rem;
                padding: 0.15rem;
                text-align: center;
                position: sticky;
                right: 0;
                background: inherit;
                z-index: 1;
            }
            th.row-actions {
                background: var(--bg-elevated);
                z-index: 2;
            }
            .col-head {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                min-width: 0;
            }
            .col-title {
                font-weight: var(--font-semibold);
            }
            .col-filter {
                width: 100%;
                box-sizing: border-box;
                min-width: 0;
                padding: 0.2rem 0.45rem;
                border: 1px solid var(--border-subtle);
                border-radius: var(--control-radius-dense);
                background: var(--bg-primary);
                color: var(--text-primary);
                font: inherit;
                font-size: var(--text-xs);
            }
            td.cell-editable {
                cursor: cell;
                min-height: 2rem;
            }
            td.cell-editable:focus-visible {
                outline: var(--focus-outline);
                outline-offset: -2px;
            }
            td.cell-editable:active {
                background: var(--glass-tint-strong);
                box-shadow: var(--platform-btn-edge-pressed);
            }
            td.cell-editing {
                padding: 0;
                cursor: text;
            }
            td.cell-editing input {
                width: 100%;
                box-sizing: border-box;
                border: 2px solid var(--accent);
                background: var(--bg-primary);
                color: var(--text-primary);
                font: inherit;
                padding: 0.35rem 0.5rem;
                outline: none;
            }
            .cell-placeholder {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }
            .schema-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                padding: var(--space-4);
            }
            .schema-card {
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-md);
                padding: var(--space-3);
                background: var(--glass-solid-medium);
            }
            .add-form {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-3);
                align-items: end;
                padding: var(--space-3) var(--space-4);
                border-bottom: 1px solid var(--border-subtle);
            }
            .pager {
                display: flex;
                justify-content: flex-end;
                padding: var(--space-3) var(--space-4);
                border-top: 1px solid var(--border-subtle);
            }
        `,
    ];

    constructor() {
        super();
        this.openConfig = null;
        this.fileId = '';
        this.tableName = '';
        this.viewMode = 'data';
        this.pageSize = DEFAULT_PAGE_SIZE;
        this.interaction = 'edit';
        this.chrome = null;
        this.suspended = false;
        this._schema = null;
        this._rows = [];
        this._nextCursor = null;
        this._hasMore = false;
        this._loading = false;
        this._error = '';
        this._columnFilters = {};
        this._draftColumnName = '';
        this._draftColumnType = 'text';
        this._draftTableName = '';
        this._showAddColumn = false;
        this._showAddTable = false;
        this._editing = null;
        this._formError = '';
        this._deletingRowId = null;
        this._exporting = '';
        this._rowsBaseUrl = '';
        this._mutateBaseUrl = '';
        this._bootstrappedFileId = '';
        this._filterTimer = null;
        this._ignoreBlurCommit = false;
        this._editDraft = '';
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useEvent('office/entry/changed', event => {
            const entry = changedOfficeEntry(event, this.activeCompany.value);
            if (entry?.kind !== 'document' || entry.entry_id !== this.fileId) return;
            this.refreshPending = true;
            this.requestUpdate();
        });
    }

    private async refreshIfIdle() {
        if (!this.refreshPending || this.refreshing || this.suspended || this._editing || this._loading || !this._schema) return;
        this.refreshPending = false;
        this.refreshing = true;
        const id = this.fileId;
        try {
            await this.refreshSchema();
            if (!this.isConnected || id !== this.fileId || this.suspended) return;
            if (this._editing) this.refreshPending = true;
            else if (this.viewMode === 'data') await this._requestRows(null, true);
        } catch (error) {
            if (id === this.fileId) this._formError = error instanceof Error ? error.message : String(error);
        } finally {
            this.refreshing = false;
            if (this.refreshPending && this.isConnected) this.requestUpdate();
        }
    }

    override disconnectedCallback(): void {
        this.schemaRequest++;
        this.refreshPending = false;
        this._rowsRequest++;
        if (this._filterTimer !== null) {
            window.clearTimeout(this._filterTimer);
            this._filterTimer = null;
        }
        super.disconnectedCallback();
    }

    _isView(): boolean {
        const capabilities = isPlainRecord(this.openConfig) ? this.openConfig.capabilities : null;
        return this.interaction === 'view' || (isPlainRecord(capabilities) && capabilities.edit === false);
    }

    _text(key: string, vars?: Record<string, string | number> | null): string {
        if (hasPlatformBus()) {
            return this.t(key === 'loading' ? 'file_viewer.loading' : `file_viewer.${key}`, vars);
        }
        const chrome = this.chrome;
        if (!chrome || typeof chrome !== 'object') {
            throw new Error('platform-data-table-host: chrome required without bus');
        }
        const template = chrome[key];
        if (typeof template !== 'string' || template.length === 0) {
            throw new Error(`platform-data-table-host: chrome.${key} required`);
        }
        if (!vars) {
            return template;
        }
        return template.replace(/\{(\w+)\}/g, (match: string, name: string) => {
            if (!Object.prototype.hasOwnProperty.call(vars, name)) {
                throw new Error(`platform-data-table-host: chrome.${key} missing ${name}`);
            }
            return String(vars[name]);
        });
    }

    protected override update(changed: PropertyValues<this>): void {
        // Lit repeat moves a keyed row through a detached fragment. Its temporary blur
        // is not a user commit. Preserve selection only if this exact editor survives.
        const active = this.shadowRoot?.activeElement;
        if (changed.has('_rows') && this._editing && !changed.has('_editing')
            && active instanceof HTMLInputElement && active.closest('td.cell-editing')) {
            const { selectionStart, selectionEnd, selectionDirection } = active;
            this._ignoreBlurCommit = true;
            try {
                super.update(changed);
            } finally {
                this._ignoreBlurCommit = false;
            }
            if (active.isConnected && this.shadowRoot?.activeElement !== active) {
                active.focus({ preventScroll: true });
                active.setSelectionRange(selectionStart, selectionEnd, selectionDirection ?? 'none');
            }
            return;
        }
        super.update(changed);
    }

    protected override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (this.suspended) {
            return;
        }
        if (changed.has('fileId')) {
            this.schemaRequest++;
            this.refreshPending = false;
            this.changes.clear();
            this.columnsChanged.clear();
        }
        const payloadChanged = changed.has('openConfig') && this.openConfig;
        if (payloadChanged) {
            this._bootstrapFromPayload();
        } else if (
            (changed.has('fileId') || changed.has('openConfig'))
            && !this.openConfig
            && typeof this.fileId === 'string'
            && this.fileId.trim().length > 0
            && this._bootstrappedFileId !== this.fileId.trim()
        ) {
            void this._bootstrapFromFileId();
        }
        if (
            (
                payloadChanged
                || changed.has('tableName')
                || changed.has('pageSize')
                || changed.has('viewMode')
            )
            && this._schema
            && this.viewMode === 'data'
        ) {
            void this._reloadRows();
        }
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        void this.refreshIfIdle();
        if (!this.suspended && !this._editing) {
            this.columnsChanged.revealOnce(id => this.renderRoot.querySelector<HTMLElement>(`th[data-column="${CSS.escape(id)}"]`));
            this.changes.revealOnce(id => this.renderRoot.querySelector<HTMLElement>(`tr[data-row="${CSS.escape(id)}"]`));
        }
        if (!this.suspended && changed.has('_editing') && this._editing) {
            const editing = this._editing;
            const previous = changed.get('_editing');
            const sameCell = Boolean(
                editing
                && previous
                && previous.rowId === editing.rowId
                && previous.column === editing.column,
            );
            if (!sameCell) {
                const input = this.renderRoot.querySelector('td.cell-editing input');
                if (input instanceof HTMLInputElement) {
                    input.focus();
                    if (editing.selectAll) {
                        input.select();
                    } else {
                        const end = input.value.length;
                        input.setSelectionRange(end, end);
                    }
                }
            }
            this._ignoreBlurCommit = false;
        }
    }

    _applySchema(snapshot: unknown): void {
        if (!isSchemaSnapshot(snapshot)) {
            throw new Error('platform-data-table-host: schema_snapshot required');
        }
        const schemaSnapshot = snapshot;
        this._schema = schemaSnapshot;
        this._error = '';
        if (this.tableName.length === 0) {
            const first = Array.isArray(schemaSnapshot.tables) ? schemaSnapshot.tables[0] : null;
            if (first && typeof first.name === 'string' && first.name.length > 0) {
                this.tableName = first.name;
            }
        }
        this.emit('data-table-schema', { schema: snapshot, tableName: this.tableName });
    }

    _bootstrapFromPayload(): void {
        const payload = handlerPayload(this.openConfig);
        this._rowsBaseUrl = requireUrl(payload.rows_url, 'rows_url');
        this._mutateBaseUrl = requireUrl(payload.mutate_url, 'mutate_url');
        this._applySchema(payload.schema_snapshot);
    }

    async _bootstrapFromFileId(): Promise<void> {
        const fileId = this.fileId.trim();
        this._bootstrappedFileId = fileId;
        this._loading = true;
        this._error = '';
        try {
            const snapshot = await this._fetchJson(
                `/documents/api/v1/data-tables/${encodeURIComponent(fileId)}`,
            );
            const snap = requireRecord(snapshot, 'snapshot');
            if (!snap.schema_snapshot) {
                throw new Error('platform-data-table-host: snapshot.schema_snapshot required');
            }
            this._rowsBaseUrl = `/documents/api/v1/data-tables/${fileId}/tables`;
            this._mutateBaseUrl = `/documents/api/v1/data-tables/${fileId}`;
            const previousTable = this.tableName;
            this._applySchema(snap.schema_snapshot);
            // A new table triggers willUpdate. An unchanged name still needs fresh rows.
            if (this.viewMode === 'data' && this.tableName === previousTable) {
                await this._reloadRows();
            }
        } catch (exc) {
            this._error = exc instanceof Error ? exc.message : String(exc);
            this.emit('editor-error', { message: this._error });
        } finally {
            this._loading = false;
        }
    }

    _mutateUrl(): string {
        if (this._mutateBaseUrl.length > 0) {
            return this._mutateBaseUrl;
        }
        return requireUrl(handlerPayload(this.openConfig).mutate_url, 'mutate_url');
    }

    _rowsUrl(): string {
        if (this._rowsBaseUrl.length > 0) {
            return this._rowsBaseUrl;
        }
        return requireUrl(handlerPayload(this.openConfig).rows_url, 'rows_url');
    }

    _pageQuery(extra?: string): string {
        const limit = Number.isInteger(this.pageSize) && this.pageSize > 0
            ? Math.min(this.pageSize, 200)
            : DEFAULT_PAGE_SIZE;
        const params = [`limit=${limit}`];
        const table = this._activeTable();
        if (table) {
            for (const column of table.columns) {
                const query = this._columnFilters[column.name];
                if (typeof query === 'string' && query.trim().length > 0) {
                    params.push(`column_q=${encodeURIComponent(`${column.name}:${query.trim()}`)}`);
                }
            }
        }
        if (extra) {
            params.push(extra);
        }
        return params.join('&');
    }

    async _fetchJson(url: string, options?: { method?: string; body?: unknown }): Promise<unknown> {
        const method = options && typeof options.method === 'string' ? options.method : 'GET';
        const request: HttpRequestSpec = { method: httpMethod(method), url };
        if (options && Object.prototype.hasOwnProperty.call(options, 'body')) {
            request.body = options.body;
        }
        if (this.documents) return this.documents.request(url, request);
        return httpRequest({ ...request, headers: companyNamespaceHeader(this.activeCompany.value) });
    }

    async refreshSchema(): Promise<void> {
        const generation = ++this.schemaRequest;
        const snapshot = await this._fetchJson(this._mutateUrl());
        if (generation !== this.schemaRequest) return;
        const snap = requireRecord(snapshot, 'snapshot');
        if (!isSchemaSnapshot(snap.schema_snapshot)) {
            throw new Error('platform-data-table-host: snapshot.schema_snapshot required');
        }
        this._schema = snap.schema_snapshot;
        this.emit('data-table-schema', { schema: this._schema, tableName: this.tableName });
        this.emit('document-state', { dirty: false });
    }

    async _reloadRows(): Promise<void> {
        await this._requestRows(null);
    }

    async loadMore(): Promise<void> {
        if (this._loading || !this._hasMore || this._nextCursor === null) return;
        await this._requestRows(this._nextCursor);
    }

    private async _requestRows(cursor: string | null, incoming = false): Promise<void> {
        const request = ++this._rowsRequest;
        const table = this.tableName;
        if (!table) {
            this._rows = [];
            this._hasMore = false;
            this._nextCursor = null;
            this._loading = false;
            return;
        }
        this._loading = true;
        this._error = '';
        try {
            const extra = cursor === null ? '' : `cursor=${encodeURIComponent(cursor)}`;
            const url = `${this._rowsUrl()}/${encodeURIComponent(table)}/rows?${this._pageQuery(extra)}`;
            const result = await this._fetchJson(url);
            if (request !== this._rowsRequest || this.tableName !== table) return;
            let page = rowsPage(result);
            // Preserve the currently loaded window when another writer changes the file.
            while (incoming && page.hasMore && page.nextCursor && page.items.length < this._rows.length) {
                const more = this._pageQuery('cursor=' + encodeURIComponent(page.nextCursor));
                const next = rowsPage(await this._fetchJson(`${this._rowsUrl()}/${encodeURIComponent(table)}/rows?${more}`));
                if (request !== this._rowsRequest || this.tableName !== table) return;
                if (!next.items.length || page.nextCursor === next.nextCursor) break;
                page = {...next, items: page.items.concat(next.items)};
            }
            if (incoming && this._editing) {
                this.refreshPending = true;
                return;
            }
            if (cursor !== null) this.changes.clear();
            if (cursor === null && this._editing && !page.items.some(row => row.row_id === this._editing?.rowId)) {
                this._cancelEdit();
            }
            this._rows = cursor === null ? page.items : [...this._rows, ...page.items];
            this.changes.observe(JSON.stringify([this.fileId, table, this._columnFilters, this.pageSize]), this._rows,
                row => String(row.row_id), row => JSON.stringify(row.values));
            this._nextCursor = page.nextCursor;
            this._hasMore = page.hasMore;
        } catch (exc) {
            if (request !== this._rowsRequest || this.tableName !== table) return;
            this._error = exc instanceof Error ? exc.message : String(exc);
            this.emit('editor-error', { message: this._error });
        } finally {
            if (request === this._rowsRequest) this._loading = false;
        }
    }

    async addRow(): Promise<void> {
        if (this._isView()) {
            return;
        }
        if (!this.tableName) {
            this._showAddTable = true;
            return;
        }
        try {
            await this._fetchJson(
                `${this._mutateUrl()}/tables/${encodeURIComponent(this.tableName)}/rows`,
                {
                    method: 'POST',
                    body: { rows: [{}] },
                },
            );
            await this.refreshSchema();
            await this._reloadRows();
        } catch (exc) {
            this._formError = exc instanceof Error ? exc.message : String(exc);
        }
    }

    async deleteRow(rowId: RowId): Promise<void> {
        if (this._isView()) {
            return;
        }
        if (!this.tableName) {
            this._formError = this._text('data_table_table_required');
            return;
        }
        const { platformConfirm } = await import('./platform-confirm-modal.js');
        const confirmed = await platformConfirm(
            this._text('data_table_delete_row_confirm', { row_id: rowId }),
            {
                title: this._text('data_table_delete_row'),
                variant: 'danger',
                confirmVariant: 'danger',
                confirmText: this._text('data_table_delete_row'),
            },
        );
        if (!confirmed) {
            return;
        }
        this._deletingRowId = rowId;
        this._formError = '';
        try {
            await this._fetchJson(
                `${this._mutateUrl()}/tables/${encodeURIComponent(this.tableName)}/rows/delete`,
                {
                    method: 'POST',
                    body: { row_ids: [rowId] },
                },
            );
            await this.refreshSchema();
            await this._reloadRows();
        } catch (exc) {
            this._formError = exc instanceof Error ? exc.message : String(exc);
        } finally {
            this._deletingRowId = null;
        }
    }

    _exportUrl(sourceFormat: string): string {
        if (!this.tableName) {
            throw new Error('platform-data-table-host: table name required for export');
        }
        return `${this._rowsUrl()}/${encodeURIComponent(this.tableName)}/export?source_format=${sourceFormat}`;
    }

    async _exportTable(sourceFormat: string): Promise<void> {
        if (sourceFormat !== 'csv' && sourceFormat !== 'xlsx') {
            throw new Error(`platform-data-table-host: invalid export format ${sourceFormat}`);
        }
        if (!this.tableName) {
            this._formError = this._text('data_table_table_required');
            return;
        }
        this._exporting = sourceFormat;
        try {
            const exported = requireRecord(await this._fetchJson(this._exportUrl(sourceFormat)), 'export');
            if (typeof exported.download_url !== 'string' || exported.download_url.length === 0) {
                throw new Error('platform-data-table-host: export must return FileRecord.download_url');
            }
            const link = document.createElement('a');
            link.href = exported.download_url;
            link.download = `${this.tableName}.${sourceFormat}`;
            link.rel = 'noopener';
            document.body.appendChild(link);
            link.click();
            link.remove();
        } catch (error) {
            this._formError = error instanceof Error ? error.message : String(error);
        } finally {
            this._exporting = '';
        }
    }

    _columnSpec(columnName: string): DataTableColumnSpec | null {
        const table = this._activeTable();
        if (!table) {
            return null;
        }
        const found = table.columns.find((column) => column.name === columnName);
        return found === undefined ? null : found;
    }

    _sameCellValue(left: unknown, right: unknown): boolean {
        if (left === right) {
            return true;
        }
        if (left === null && right === undefined) {
            return true;
        }
        if (left === undefined && right === null) {
            return true;
        }
        return JSON.stringify(left) === JSON.stringify(right);
    }

    _coercePatchValue(column: DataTableColumnSpec, rawValue: unknown): unknown {
        const columnType = column.column_type;
        const invalid = () => new Error(
            this._text('data_table_cell_invalid', {
                column: column.name,
                column_type: columnType === undefined ? '' : columnType,
            }),
        );
        if (rawValue === null || rawValue === undefined) {
            if (column.not_null) {
                throw invalid();
            }
            return null;
        }
        const asString = typeof rawValue === 'string' ? rawValue : String(rawValue);
        const trimmed = asString.trim();
        if (trimmed.length === 0) {
            if (column.not_null) {
                throw invalid();
            }
            return null;
        }
        if (columnType === 'text') {
            return asString;
        }
        if (columnType === 'integer') {
            const negative = trimmed.startsWith('-');
            const digits = negative ? trimmed.slice(1) : trimmed;
            if (digits.length === 0 || !/^\d+$/.test(digits)) {
                throw invalid();
            }
            return Number.parseInt(trimmed, 10);
        }
        if (columnType === 'real') {
            const parsed = Number(trimmed);
            if (!Number.isFinite(parsed)) {
                throw invalid();
            }
            return parsed;
        }
        if (columnType === 'boolean') {
            const token = trimmed.toLowerCase();
            if (token === 'true' || token === '1' || token === 'yes') {
                return true;
            }
            if (token === 'false' || token === '0' || token === 'no') {
                return false;
            }
            throw invalid();
        }
        if (columnType === 'datetime') {
            try {
                return utcInstant(trimmed);
            } catch (error) {
                if (error instanceof RangeError) throw invalid();
                throw error;
            }
        }
        if (columnType === 'json') {
            try {
                return JSON.parse(trimmed);
            } catch (err) {
                if (!(err instanceof SyntaxError)) throw err;
                throw invalid();
            }
        }
        if (columnType === 'file_ref') {
            return trimmed;
        }
        throw invalid();
    }

    async _patchCell(rowId: RowId, columnName: string, rawValue: unknown): Promise<void> {
        if (this._isView()) {
            return;
        }
        const column = this._columnSpec(columnName);
        if (!column) {
            this._formError = this._text('data_table_cell_invalid', {
                column: columnName,
                column_type: 'unknown',
            });
            return;
        }
        let typed;
        try {
            typed = this._coercePatchValue(column, rawValue);
        } catch (exc) {
            this._formError = exc instanceof Error ? exc.message : String(exc);
            return;
        }
        const currentRow = this._rows.find((row) => row.row_id === rowId);
        const current = currentRow && currentRow.values ? currentRow.values[columnName] : null;
        if (this._sameCellValue(current, typed)) {
            return;
        }
        this._formError = '';
        this._rows = this._rows.map((row) => {
            if (row.row_id !== rowId) {
                return row;
            }
            const values = row.values === undefined ? {} : row.values;
            return { ...row, values: { ...values, [columnName]: typed } };
        });
        try {
            await this._fetchJson(
                `${this._mutateUrl()}/tables/${encodeURIComponent(this.tableName)}/rows/${rowId}`,
                {
                    method: 'PATCH',
                    body: { values: { [columnName]: typed } },
                },
            );
        } catch (exc) {
            this._formError = exc instanceof Error ? exc.message : String(exc);
            await this._reloadRows();
        }
    }

    showAddColumn(): void {
        if (this._isView()) {
            return;
        }
        this._showAddColumn = true;
        this._showAddTable = false;
        this._formError = '';
    }

    showAddTable(): void {
        if (this._isView()) {
            return;
        }
        this._showAddTable = true;
        this._showAddColumn = false;
        this._formError = '';
    }

    async _submitAddColumn(): Promise<void> {
        const name = this._draftColumnName.trim();
        if (!name) {
            this._formError = this._text('data_table_column_name_required');
            return;
        }
        if (!this.tableName) {
            this._formError = this._text('data_table_table_required');
            return;
        }
        this._formError = '';
        this._loading = true;
        try {
            await this._fetchJson(
                `${this._mutateUrl()}/tables/${encodeURIComponent(this.tableName)}/columns`,
                {
                    method: 'POST',
                    body: {
                        name,
                        column_type: this._draftColumnType,
                        not_null: false,
                    },
                },
            );
            this._draftColumnName = '';
            this._showAddColumn = false;
            await this.refreshSchema();
            await this._reloadRows();
        } catch (exc) {
            this._formError = exc instanceof Error ? exc.message : String(exc);
        } finally {
            this._loading = false;
        }
    }

    async _submitAddTable(): Promise<void> {
        const name = this._draftTableName.trim();
        if (!name) {
            this._formError = this._text('data_table_table_name_required');
            return;
        }
        this._formError = '';
        this._loading = true;
        try {
            await this._fetchJson(`${this._mutateUrl()}/tables`, {
                method: 'POST',
                body: {
                    name,
                    columns: [{ name: 'value', column_type: 'text', not_null: false }],
                },
            });
            this._draftTableName = '';
            this._showAddTable = false;
            this.tableName = name;
            await this.refreshSchema();
            await this._reloadRows();
        } catch (exc) {
            this._formError = exc instanceof Error ? exc.message : String(exc);
        } finally {
            this._loading = false;
        }
    }

    _activeTable(): DataTableSpec | null {
        const schema = this._schema;
        if (!schema || !Array.isArray(schema.tables)) {
            return null;
        }
        const found = schema.tables.find((table) => table.name === this.tableName);
        if (!found) {
            return null;
        }
        return found;
    }

    _setTable(name: string): void {
        if (typeof name !== 'string' || name.length === 0) {
            throw new Error('platform-data-table-host: table name required');
        }
        if (this.tableName === name) {
            return;
        }
        this.tableName = name;
        this._columnFilters = {};
        this._editing = null;
        this.emit('data-table-schema', { schema: this._schema, tableName: name });
    }

    _setViewMode(mode: string): void {
        if (mode !== 'data' && mode !== 'schema') {
            throw new Error(`platform-data-table-host: invalid viewMode ${mode}`);
        }
        this.viewMode = mode;
        this._editing = null;
    }

    _setPageSize(size: number): void {
        if (size !== 50 && size !== 100) {
            throw new Error(`platform-data-table-host: invalid pageSize ${size}`);
        }
        this.pageSize = size;
    }

    _filterValue(columnName: string): string {
        const value = this._columnFilters[columnName];
        return typeof value === 'string' ? value : '';
    }

    _onColumnFilterInput(columnName: string, value: string): void {
        this._rowsRequest++;
        this._columnFilters = { ...this._columnFilters, [columnName]: value };
        if (this._filterTimer !== null) {
            window.clearTimeout(this._filterTimer);
        }
        this._filterTimer = window.setTimeout(() => {
            this._filterTimer = null;
            void this._reloadRows();
        }, 250);
    }

    _beginEdit(rowId: RowId, columnName: string, options?: { draft?: string; selectAll?: boolean }): void {
        if (this._isView()) {
            return;
        }
        const current = this._editing;
        if (current && current.rowId === rowId && current.column === columnName) {
            return;
        }
        if (current) {
            const open = this.renderRoot.querySelector('td.cell-editing input');
            const previousValue = open instanceof HTMLInputElement ? open.value : this._editDraft;
            this._ignoreBlurCommit = true;
            void this._patchCell(current.rowId, current.column, previousValue);
        }
        const row = this._rows.find((item) => item.row_id === rowId);
        const display = row ? String(this._cellValue(row, columnName)) : '';
        const draftOption = options && Object.prototype.hasOwnProperty.call(options, 'draft')
            ? options.draft
            : display;
        const draft = typeof draftOption === 'string' ? draftOption : '';
        this._editDraft = draft;
        this._editing = {
            rowId,
            column: columnName,
            draft,
            selectAll: Boolean(options && options.selectAll),
        };
    }

    _commitEdit(rawValue: string): void {
        const editing = this._editing;
        if (!editing) {
            return;
        }
        this._ignoreBlurCommit = true;
        this._editing = null;
        this._editDraft = '';
        void this._patchCell(editing.rowId, editing.column, rawValue);
    }

    _cancelEdit(): void {
        this._ignoreBlurCommit = true;
        this._editing = null;
        this._editDraft = '';
    }

    _onEditInput(event: Event): void {
        if (!(event.target instanceof HTMLInputElement)) {
            return;
        }
        this._editDraft = event.target.value;
    }

    _onEditKeydown(event: KeyboardEvent): void {
        if (!(event.target instanceof HTMLInputElement)) {
            return;
        }
        if (event.isComposing) return;
        const cell = this._editing;
        if (event.key === 'Enter') {
            event.preventDefault();
            this._commitEdit(event.target.value);
            void this._restoreCell(cell);
            return;
        }
        if (event.key === 'Tab') {
            event.preventDefault();
            const editing = this._editing;
            const value = event.target.value;
            this._commitEdit(value);
            if (!editing) {
                return;
            }
            const next = this._neighborColumn(editing.column, event.shiftKey ? -1 : 1);
            if (next) {
                this._beginEdit(editing.rowId, next, { selectAll: true });
            }
            return;
        }
        if (event.key === 'Escape') {
            event.preventDefault();
            this._cancelEdit();
            void this._restoreCell(cell);
        }
    }

    private async _restoreCell(cell: EditingCell | null): Promise<void> {
        if (!cell) return;
        await this.updateComplete;
        if (!this.isConnected || this._editing || this.shadowRoot?.activeElement) return;
        const row = this._rows.findIndex(item => item.row_id === cell.rowId);
        const column = this._activeTable()?.columns.findIndex(item => item.name === cell.column);
        if (row < 0 || column === undefined || column < 0) return;
        this.renderRoot.querySelectorAll('tbody tr')[row]?.querySelectorAll<HTMLElement>('td.cell-editable')[column]?.focus();
    }

    _onEditBlur(event: Event): void {
        if (this._ignoreBlurCommit) {
            this._ignoreBlurCommit = false;
            return;
        }
        if (!(event.target instanceof HTMLInputElement)) {
            return;
        }
        void this._commitEdit(event.target.value);
    }

    _neighborColumn(columnName: string, delta: number): string | null {
        const table = this._activeTable();
        if (!table) {
            return null;
        }
        const names = table.columns.map((column) => column.name);
        const index = names.indexOf(columnName);
        if (index < 0) {
            return null;
        }
        const next = index + delta;
        if (next < 0 || next >= names.length) {
            return null;
        }
        const value = names[next];
        return value === undefined ? null : value;
    }

    _onCellKeydown(event: KeyboardEvent, rowId: RowId, columnName: string): void {
        if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey) {
            return;
        }
        if (event.key === 'Enter' || event.key === 'F2') {
            event.preventDefault();
            this._beginEdit(rowId, columnName, { selectAll: true });
            return;
        }
        if (event.key.length === 1) {
            event.preventDefault();
            this._beginEdit(rowId, columnName, { draft: event.key, selectAll: false });
        }
    }

    _onGridScroll(event: Event): void {
        if (this._isView()) {
            return;
        }
        const target = event.currentTarget;
        if (!(target instanceof HTMLElement)) {
            return;
        }
        const remaining = target.scrollHeight - target.scrollTop - target.clientHeight;
        if (remaining < 80 && this._hasMore && !this._loading) {
            void this.loadMore();
        }
    }

    _renderToolbar(): TemplateResult {
        const schema = this._schema;
        const tables = schema && Array.isArray(schema.tables) ? schema.tables : [];
        const editable = !this._isView();
        const canExport = this.tableName.length > 0;
        return html`
            <div class="toolbar">
                <div class="toolbar-start">
                    ${tables.map((table) => html`
                        <platform-button toolbar
                            class="table-tab ${this.tableName === table.name ? 'is-active' : ''}"
                            density="dense"
                            variant="ghost"
                            aria-label=${table.name}
                            aria-pressed=${this.tableName === table.name ? 'true' : 'false'}
                            @click=${() => this._setTable(table.name)}
                        >${table.name}</platform-button>
                    `)}
                    ${editable ? html`
                        <span class="toolbar-sep" aria-hidden="true"></span>
                        <platform-button toolbar
                            icon-only
                            density="dense"
                            variant="ghost"
                            class=${this.viewMode === 'data' ? 'table-tab is-active' : 'table-tab'}
                            aria-label=${this._text('data_table_view_data')}
                            title=${this._text('data_table_view_data')}
                            @click=${() => this._setViewMode('data')}
                        >
                            <platform-icon name="list" size="16"></platform-icon>
                        </platform-button>
                        <platform-button toolbar
                            icon-only
                            density="dense"
                            variant="ghost"
                            class=${this.viewMode === 'schema' ? 'table-tab is-active' : 'table-tab'}
                            aria-label=${this._text('data_table_view_schema')}
                            title=${this._text('data_table_view_schema')}
                            @click=${() => this._setViewMode('schema')}
                        >
                            <platform-icon name="adjustment" size="16"></platform-icon>
                        </platform-button>
                        <platform-button toolbar
                            density="dense"
                            variant="ghost"
                            class=${this.pageSize === 50 ? 'table-tab is-active' : 'table-tab'}
                            aria-label=${this._text('data_table_page_size')}
                            @click=${() => this._setPageSize(50)}
                        >50</platform-button>
                        <platform-button toolbar
                            density="dense"
                            variant="ghost"
                            class=${this.pageSize === 100 ? 'table-tab is-active' : 'table-tab'}
                            aria-label=${this._text('data_table_page_size')}
                            @click=${() => this._setPageSize(100)}
                        >100</platform-button>
                    ` : nothing}
                </div>
                <div class="toolbar-end">
                    ${editable ? html`
                        <platform-button toolbar
                            icon-only
                            density="dense"
                            variant="ghost"
                            aria-label=${this._text('data_table_add_table')}
                            title=${this._text('data_table_add_table')}
                            @click=${() => this.showAddTable()}
                        >
                            <platform-icon name="table" size="16"></platform-icon>
                        </platform-button>
                        <platform-button toolbar
                            icon-only
                            density="dense"
                            variant="ghost"
                            aria-label=${this._text('data_table_add_column')}
                            title=${this._text('data_table_add_column')}
                            ?disabled=${this.tableName.length === 0}
                            @click=${() => this.showAddColumn()}
                        >
                            <platform-icon name="layers" size="16"></platform-icon>
                        </platform-button>
                        <platform-button toolbar
                            icon-only
                            density="dense"
                            variant="ghost"
                            aria-label=${this._text('data_table_add_row')}
                            title=${this._text('data_table_add_row')}
                            ?disabled=${this.tableName.length === 0}
                            @click=${() => { void this.addRow(); }}
                        >
                            <platform-icon name="plus" size="16"></platform-icon>
                        </platform-button>
                        <span class="toolbar-sep" aria-hidden="true"></span>
                    ` : nothing}
                    <platform-button toolbar
                        icon-only
                        density="dense"
                        variant="ghost"
                        aria-label=${this._text('data_table_export_csv')}
                        title=${this._text('data_table_export_csv')}
                        ?disabled=${!canExport || this._exporting.length > 0}
                        @click=${() => this._exportTable('csv')}
                    >
                        <platform-icon file-icon name="csv" size="16"></platform-icon>
                    </platform-button>
                    <platform-button toolbar
                        icon-only
                        density="dense"
                        variant="ghost"
                        aria-label=${this._text('data_table_export_xlsx')}
                        title=${this._text('data_table_export_xlsx')}
                        ?disabled=${!canExport || this._exporting.length > 0}
                        @click=${() => this._exportTable('xlsx')}
                    >
                        <platform-icon file-icon name="xlsx" size="16"></platform-icon>
                    </platform-button>
                </div>
            </div>
        `;
    }

    _renderAddForms(): unknown {
        if (this._isView() || (!this._showAddColumn && !this._showAddTable)) {
            return nothing;
        }
        return html`
            <div class="add-form">
                ${this._showAddTable ? html`
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this._text('data_table_table_name')}
                        .placeholder=${this._text('data_table_table_name_placeholder')}
                        .value=${this._draftTableName}
                        @change=${(e: CustomEvent<{ value: string }>) => { this._draftTableName = e.detail.value; }}
                    ></platform-field>
                    <platform-button
                        ?disabled=${this._loading || this._draftTableName.trim().length === 0}
                        @click=${() => { void this._submitAddTable(); }}
                    >
                        ${this._text('data_table_create_submit')}
                    </platform-button>
                ` : nothing}
                ${this._showAddColumn ? html`
                    <platform-field
                        type="string"
                        mode="edit"
                        .label=${this._text('data_table_column_name')}
                        .placeholder=${this._text('data_table_column_name_placeholder')}
                        .value=${this._draftColumnName}
                        @change=${(e: CustomEvent<{ value: string }>) => { this._draftColumnName = e.detail.value; }}
                    ></platform-field>
                    <platform-field
                        type="enum"
                        mode="edit"
                        .label=${this._text('data_table_column_type')}
                        .value=${this._draftColumnType}
                        .config=${{ values: COLUMN_TYPES }}
                        @change=${(e: CustomEvent<{ value: string }>) => { this._draftColumnType = e.detail.value; }}
                    ></platform-field>
                    <platform-button
                        ?disabled=${this._loading || this._draftColumnName.trim().length === 0}
                        @click=${() => { void this._submitAddColumn(); }}
                    >
                        ${this._text('data_table_add_column_submit')}
                    </platform-button>
                ` : nothing}
            </div>
        `;
    }

    _renderSchema(): TemplateResult {
        const table = this._activeTable();
        if (!table) {
            return html`<div class="status">${this._text('data_table_empty')}</div>`;
        }
        return html`
            <div class="schema-list">
                <div class="schema-card">
                    <strong>${table.name}</strong>
                    <span> · ${this._text('data_table_row_count', { count: table.row_count === undefined ? 0 : table.row_count })}</span>
                    ${table.columns.map((column) => html`
                        <div>${column.name}: ${column.column_type}${column.not_null ? ' NOT NULL' : ''}</div>
                    `)}
                </div>
            </div>
        `;
    }

    _cellValue(row: DataTableRow, columnName: string): string | number | boolean {
        const values = row.values;
        if (!values || typeof values !== 'object') {
            return '';
        }
        const value = values[columnName];
        if (value === null || value === undefined) {
            return '';
        }
        if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
            return value;
        }
        return JSON.stringify(value);
    }

    _renderPager(): unknown {
        if (!this._hasMore) {
            return nothing;
        }
        return html`
            <div class="pager">
                <platform-button
                    ?disabled=${this._loading}
                    @click=${() => { void this.loadMore(); }}
                >${this._text('data_table_next')}</platform-button>
            </div>
        `;
    }

    _renderGrid(): TemplateResult {
        const table = this._activeTable();
        if (!table) {
            return html`<div class="status">${this._text('data_table_empty')}</div>`;
        }
        const columns = table.columns;
        this.columnsChanged.observe(JSON.stringify([this.fileId, this.tableName]), columns, col => col.name,
            col => JSON.stringify([col.column_type, col.not_null]));
        const editable = !this._isView();
        const editing = this._editing;
        return html`
            ${this.changes.removedCount ? this.changes.removalNotice(this.t('list_removed', null, 'platform')) : nothing}
            <div class="grid-wrap" @scroll=${this._onGridScroll}>
                <table>
                    <thead>
                        <tr>
                            <th class="sys">row_id</th>
                            ${columns.map((column) => html`
                                <th data-column=${column.name} ?data-remote-change=${this.columnsChanged.has(column.name)}>
                                    <div class="col-head">
                                        <span class="col-title">${column.name}</span>
                                        <input
                                            type="search"
                                            data-canon="search-as-you-type"
                                            class="col-filter"
                                            aria-label=${[column.name, this._text('data_table_column_filter_placeholder')].join(' · ')}
                                            placeholder=${this._text('data_table_column_filter_placeholder')}
                                            .value=${this._filterValue(column.name)}
                                            @input=${(e: Event) => this._onColumnFilterInput(column.name, inputValue(e))}
                                        />
                                    </div>
                                </th>
                            `)}
                            ${editable ? html`<th class="row-actions"></th>` : nothing}
                        </tr>
                    </thead>
                    <tbody>
                        ${repeat(this._rows, row => row.row_id ?? row, row => html`
                            <tr data-row=${row.row_id} ?data-remote-change=${this.changes.has(String(row.row_id))}>
                                <td class="sys">${row.row_id}</td>
                                ${columns.map((column) => {
                                    const isEditing = editable
                                        && editing
                                        && editing.rowId === row.row_id
                                        && editing.column === column.name;
                                    const display = this._cellValue(row, column.name);
                                    if (isEditing) {
                                        return html`<td class="cell-editing">
                                            <input
                                                data-canon="inline-edit"
                                                aria-label=${[column.name, row.row_id].join(' · ')}
                                                .value=${this._editDraft}
                                                @input=${this._onEditInput}
                                                @keydown=${this._onEditKeydown}
                                                @blur=${this._onEditBlur}
                                            />
                                        </td>`;
                                    }
                                    const empty = display === '';
                                    return html`<td
                                        ?data-remote-change=${changeHighlight(JSON.stringify(
                                            [this.fileId, this.tableName, row.row_id, column.name]), String(display))}
                                        class=${editable ? 'cell-editable' : ''}
                                        tabindex=${editable ? '0' : nothing}
                                        @click=${editable ? () => this._beginEdit(requireRowId(row.row_id), column.name, { selectAll: true }) : undefined}
                                        @keydown=${editable ? (e: KeyboardEvent) => this._onCellKeydown(e, requireRowId(row.row_id), column.name) : undefined}
                                    >${empty
                                        ? (editable
                                            ? html`<span class="cell-placeholder">${this._text('data_table_cell_edit_hint')}</span>`
                                            : '')
                                        : display}</td>`;
                                })}
                                ${editable ? html`
                                    <td class="row-actions">
                                        <platform-button
                                            icon-only
                                            density="dense"
                                            variant="ghost"
                                            danger
                                            aria-label=${this._text('data_table_delete_row')}
                                            title=${this._text('data_table_delete_row')}
                                            ?disabled=${this._deletingRowId === row.row_id || this._loading}
                                            @click=${(event: Event) => {
                                                event.stopPropagation();
                                                void this.deleteRow(requireRowId(row.row_id));
                                            }}
                                        >
                                            <platform-icon name="trash" size="14"></platform-icon>
                                        </platform-button>
                                    </td>
                                ` : nothing}
                            </tr>
                        `)}
                    </tbody>
                </table>
                ${this._loading ? html`<div class="status">${this._text('loading')}</div>` : nothing}
            </div>
            ${this._renderPager()}
        `;
    }

    override render(): TemplateResult {
        if (this._error) {
            return html`<div class="error">${this._error}</div>`;
        }
        if (!this._schema) {
            return html`<div class="status">${this._text('loading')}</div>`;
        }
        return html`
            ${this._renderToolbar()}
            ${this._formError
                ? html`<p class="form-error banner">${this._formError}</p>`
                : nothing}
            ${this._renderAddForms()}
            ${this.viewMode === 'schema' ? this._renderSchema() : this._renderGrid()}
        `;
    }
}

customElements.define('platform-data-table-host', PlatformDataTableHost);
