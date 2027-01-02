/**
 * OfficeDocumentsExplorerPage — file explorer (Untitled UI pattern).
 *
 * Маршрут `/documents`. Дерево каталогов + toolbar + list/grid + details panel.
 */

import { deepFindFocusable } from '@platform/lib/components/fields/platform-field-shell.js';
import { html, nothing } from 'lit';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ResourceController, ControllerFor } from '@platform/lib/base/use-resource.js';
import type { EditorOrigin, OfficeDocumentItem } from '../events/documents.types.js';
import { changedOfficeEntry } from '@platform/lib/events/office-entry.js';
import { buildDocumentsListPayload, isOfficeDocumentItem } from '../events/documents.types.js';

function documentFileId(doc: OfficeDocumentItem): string {
    const fileId = doc.file_id;
    if (fileId === undefined || fileId.length === 0) {
        throw new Error('documents explorer: file_id required');
    }
    return fileId;
}

function recentOrderIndex(order: ReadonlyMap<string, number>, fileId: string): number {
    const index = order.get(fileId);
    if (index === undefined) {
        throw new Error('documents explorer: recent file index missing');
    }
    return index;
}
import { preserveFileEntryFocus } from '@platform/lib/components/file-entry.js';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { buttonStyles } from '@platform/lib/styles/shared/button.styles.js';
import { documentsExplorerStyles } from '../styles/documents-explorer.styles.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import {
    getActivePlatformNamespaceName,
    setPlatformNamespaceSelection,
} from '@platform/lib/utils/platform-namespace.js';
import {
    documentsExplorerPageQuery,
    documentsExplorerQueryNamespace,
} from '../_helpers/documents-explorer-query.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { formatFileRetentionRemaining } from '@platform/lib/utils/format-file-retention.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { storageGet, storageSet } from '@platform/lib/utils/platform-storage.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-file-table.js';
import '@platform/lib/components/platform-file-row.js';
import '@platform/lib/components/platform-file-card.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/layout/page-header.js';
import '../components/office-integration-banner.js';
import '../components/office-file-toolbar.js';
import '../components/office-file-details-panel.js';
import '../components/office-entry-actions-menu.js';
import '../components/office-catalog-semantic-search-results.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';

const VIEW_MODE_STORAGE_KEY = 'documents_explorer_view_mode';
const SEARCH_DEBOUNCE_MS = 300;
const RAG_INDEX_STATUS_VALUES = new Set(['ready', 'pending', 'failed', 'absent']);

function stringList(value: string[] | null | undefined): string[] {
    if (value === undefined || value === null) return [];
    return value;
}

function documentItems(value: OfficeDocumentItem[] | null | undefined): OfficeDocumentItem[] {
    if (value === undefined || value === null) return [];
    return value;
}

function officeDocumentList(value: unknown): OfficeDocumentItem[] {
    if (!isPlainRecord(value) || !Array.isArray(value.items)) return [];
    const items: OfficeDocumentItem[] = [];
    for (const item of value.items) {
        if (!isOfficeDocumentItem(item)) {
            throw new Error('documents explorer: document item must be an OfficeDocumentItem');
        }
        items.push(item);
    }
    return items;
}

export class OfficeDocumentsExplorerPage extends PlatformPage {
    static i18nNamespace = 'documents';

    static override properties: PropertyDeclarations = {
        initialExplorerView: { type: String, attribute: false },
        _dragOver: { state: true },
    }
    declare initialExplorerView: string;
    declare _dragOver: boolean;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        buttonStyles,
        documentsExplorerStyles,
        changeStyles,
    ];

    constructor() {
        super();
        this.initialExplorerView = 'catalog';
        this._dragOver = false;
        this._integration = this.useOp('office/integration_status');
        this._catalogs = this.useResource('office/catalogs', { autoload: true });
        this._documents = this.useOp('office/documents');
        this._deleted = this.useOp('office/documents_deleted');
        this._remove = this.useOp('office/document_remove');
        this._restore = this.useOp('office/document_restore');
        this._permanentDelete = this.useOp('office/document_permanent_delete');
        this._shareCreate = this.useOp('office/document_share_create');
        this._catalogRagSearch = this.useOp('office/catalog_rag_search');
        this._move = this.useOp('office/document_move');
        this._lastLoadKey = '';
        this._lastContentSearchKey = '';
        this._localeSel = this.select((s) => s.i18n.locale);
        this._routerSearchSel = this.select((s) => s.router.search);
        this._authSel = this.select((s) => s.auth.user);
        this._accessModalOpened = false;
        this._deepLinkApplied = '';
        this._deepLinkMissing = '';
    }
    private _integration: OpController;
    private _catalogs: ResourceController;
    private _documents: ControllerFor<'office/documents'>;
    private _deleted: OpController;
    private _remove: OpController;
    private _restore: OpController;
    private _permanentDelete: OpController;
    private _shareCreate: OpController;
    private _catalogRagSearch: OpController;
    private _move: OpController;
    private _lastLoadKey: string;
    private _lastContentSearchKey: string;
    private _localeSel: SelectController<unknown>;
    private _routerSearchSel: SelectController<unknown>;
    private _authSel: SelectController<unknown>;
    private _accessModalOpened: boolean;
    private _deepLinkApplied: string;
    private _deepLinkMissing: string;
    private _searchTimer: number | undefined;
    private origin: EditorOrigin | null = null;
    private area: HTMLElement | null = null;
    private anchor: { id: string; offset: number; width: number; height: number } | null = null;
    private readonly resize = new ResizeObserver(() => this.alignEntry());
    private frame = 0;
    private readonly changes = new ChangedEntries(this);


    override connectedCallback(): void {
        super.connectedCallback();
        if (!this._integration.lastResult && !this._integration.busy) {
            this._integration.run(null);
        }
        const origin = this._documents.state.editorOrigin;
        if (origin) {
            if (origin.companyId === this._companyId() && origin.namespace === getActivePlatformNamespaceName(origin.companyId)
                && origin.routeKey === this.getCurrentRouteKey()) this.origin = origin;
            this._documents.consumeEditorOrigin(null);
        }
        this._restoreViewMode();
        if (this.initialExplorerView === 'recent') {
            this._documents.setExplorerView({ explorerView: 'recent' });
        }
        // Release the old folder link before the selection effect reloads the explorer.
        this.useEvent(CoreEvents.UI_NAMESPACE_SELECT_REQUESTED, ({ payload }) => {
            if (!isPlainRecord(payload) || payload.company_id !== this._companyId()) return;
            const linked = documentsExplorerQueryNamespace(this._explorerQuery());
            if (linked && linked !== payload.selection) this.navigate('documents_list', {}, { replace: true });
        });
        this.useEvent(CoreEvents.UI_DOCUMENTS_RELOAD_REQUESTED, () => this._onNamespaceReload());
        this.useEvent('office/entry/changed', event => {
            const entry = changedOfficeEntry(event, this._companyId());
            if (!entry) return;
            const {kind, entry_id} = entry;
            this.changes.mark(kind === 'catalog' ? 'catalog:' + entry_id : entry_id);
            this._lastContentSearchKey = '';
            if (kind === 'document') this._lastLoadKey = '';
        });
    }

    override disconnectedCallback(): void {
        window.clearTimeout(this._searchTimer);
        this._searchTimer = undefined;
        this.resize.disconnect();
        this.area = null;
        this.anchor = null;
        this.origin = null;
        cancelAnimationFrame(this.frame);
        super.disconnectedCallback();
    }

    protected override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        const area = this.renderRoot.querySelector<HTMLElement>('.files-area');
        if (area !== this.area) {
            this.resize.disconnect();
            this.area = area;
            if (area) this.resize.observe(area);
        }
        cancelAnimationFrame(this.frame);
        this.frame = requestAnimationFrame(() => {
            this.alignEntry();
            if (!this._catalogs.loading && !this._documents.busy && !this._deleted.busy) {
                this.changes.revealOnce(id => this.fileEntry(id));
            }
        });
    }

    private fileEntry(id: string) {
        return this.area?.querySelector<HTMLElement>(`[item-key="${CSS.escape(id)}"]`);
    }

    private readonly rememberScroll = () => {
        const id = this._documents.state.selectedFileId;
        const entry = id && this.fileEntry(id);
        if (!this.area || !entry) {
            this.anchor = null;
            return;
        }
        const { clientWidth: width, clientHeight: height } = this.area;
        // WebKit can scroll to the new grid end before ResizeObserver restores the selected file.
        if (this.anchor?.id === id && (this.anchor.width !== width || this.anchor.height !== height)) return;
        const offset = entry.getBoundingClientRect().top - this.area.getBoundingClientRect().top;
        this.anchor = offset >= 0 && offset < height ? { id, offset, width, height } : null;
    };

    /** Keep the same file in view across list refresh, column changes and rotation. */
    private alignEntry() {
        const area = this.area;
        if (!area || !area.isConnected) return;
        const state = this._documents.state;
        const id = state.selectedFileId;
        if (this.origin && (this.origin.fileId !== id || this.origin.companyId !== this._companyId()
            || this.origin.namespace !== getActivePlatformNamespaceName(this.origin.companyId))) this.origin = null;
        if (!id || this.anchor?.id !== id) this.anchor = null;
        if (!id || (this.origin && state.busy)) return;
        const entry = this.fileEntry(id);
        if (!entry) {
            this.origin = null;
            this.anchor = null;
            return;
        }
        const point = this.origin ?? this.anchor;
        if (!point) {
            this.rememberScroll();
            return;
        }
        const rect = entry.getBoundingClientRect();
        const offset = Math.max(0, Math.min(point.offset, area.clientHeight - rect.height));
        const delta = rect.top - area.getBoundingClientRect().top - offset;
        if (Math.abs(delta) > 1) area.scrollTop += delta;
        if (this.origin && document.activeElement === document.body) {
            entry.shadowRoot?.querySelector<HTMLElement>('.file-name')?.focus({ preventScroll: true });
        }
        this.origin = null;
        this.anchor = { id, offset, width: area.clientWidth, height: area.clientHeight };
    }

    private _restoreViewMode() {
        const raw = storageGet(platformStorageKey('office', VIEW_MODE_STORAGE_KEY));
        if (raw === 'list' || raw === 'grid') {
            this._documents.setViewMode({ viewMode: raw });
        }
    }

    private _persistViewMode(mode: unknown) {
        if (mode !== 'list' && mode !== 'grid') return;
        storageSet(platformStorageKey('office', VIEW_MODE_STORAGE_KEY), mode);
    }

    private _onNamespaceReload() {
        this.changes.clear();
        this._lastLoadKey = '';
        this._lastContentSearchKey = '';
        this._documents.clearFilter(null);
        this._documents.setSearchQuery({ searchQuery: '' });
        this._documents.clearFileSelection(null);
        this._catalogs.load();
    }

    protected override update(changed: PropertyValues<this>): void {
        preserveFileEntryFocus(this.shadowRoot, () => super.update(changed));
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        this._ensureSearchMode();
        this._applyExplorerQuery();
        this._maybeReloadDocs();
        this._maybeRunContentSearch();
        this._ensureActiveCatalog();
        this._maybeOpenAccessFromQuery();
    }

    private _companyId() {
        const user = this._authSel.value;
        if (!isPlainRecord(user) || typeof user.company_id !== 'string') return '';
        return user.company_id.trim();
    }

    private _explorerQuery() {
        return documentsExplorerPageQuery(
            this._routerSearchSel.value,
            window.location.search,
        );
    }

    private _applyExplorerQuery() {
        const query = this._explorerQuery();
        const targetNs = documentsExplorerQueryNamespace(query);
        const companyId = this._companyId();
        if (targetNs.length > 0) {
            if (companyId.length === 0) {
                return;
            }
            if (getActivePlatformNamespaceName(companyId) !== targetNs) {
                setPlatformNamespaceSelection(companyId, targetNs);
                return;
            }
        }
        if (query.catalogId.length === 0) {
            return;
        }
        if (this._catalogs.loading || this._catalogs.refreshing) {
            return;
        }
        const catalog = this._catalogById(query.catalogId);
        if (!catalog) {
            if (this._deepLinkMissing !== query.catalogId) {
                this._deepLinkMissing = query.catalogId;
                this.toast('toast.catalog_open_failed', { type: 'error' });
            }
            return;
        }
        const appliedKey = `${targetNs}|${query.catalogId}`;
        if (
            this._deepLinkApplied === appliedKey
            && this._documents.state.activeCatalogId === query.catalogId
        ) {
            return;
        }
        this._deepLinkApplied = appliedKey;
        this._documents.setExplorerView({ explorerView: 'catalog' });
        this._documents.setActiveCatalog({ catalogId: query.catalogId });
        this._documents.setFilterCatalogs({ catalogIds: [query.catalogId] });
        for (const ancestor of this._catalogAncestorChain(query.catalogId)) {
            this._documents.setCatalogExpanded({ catalogId: ancestor.catalog_id, expanded: true });
        }
        if (this.origin?.catalogId !== query.catalogId) this._documents.clearFileSelection(null);
        this._lastLoadKey = '';
    }

    private _maybeOpenAccessFromQuery() {
        if (this._accessModalOpened) {
            return;
        }
        const query = this._explorerQuery();
        if (!query.access || query.catalogId.length === 0) {
            return;
        }
        const catalog = this._catalogById(query.catalogId);
        if (!catalog) {
            return;
        }
        this._accessModalOpened = true;
        this._documents.setActiveCatalog({ catalogId: query.catalogId });
        this._documents.setFilterCatalogs({ catalogIds: [query.catalogId] });
        this._onCatalogAccess(catalog);
    }

    private _ragIndexStatusLabel(status: unknown) {
        if (typeof status !== 'string' || !RAG_INDEX_STATUS_VALUES.has(status)) {
            return '';
        }
        return this.t(`rag_index.${status}`);
    }

    private _semanticSearchAvailable() {
        const catalogId = this._activeCatalogId();
        if (!catalogId) return false;
        const catalogs = this._catalogItems();
        const active = catalogs.find((item: Record<string, unknown>) => item.catalog_id === catalogId);
        if (!active) return false;
        return active.rag_index_enabled === true;
    }

    private _ensureSearchMode() {
        const state = this._documents.state;
        if (state.explorerView !== 'catalog' || !this._activeCatalogId()) {
            if (state.searchMode !== 'files') {
                this._documents.setSearchMode({ searchMode: 'files' });
            }
            return;
        }
        if (state.searchMode === 'semantic' && !this._semanticSearchAvailable()) {
            this._documents.setSearchMode({ searchMode: 'files' });
        }
    }

    private _maybeRunContentSearch() {
        const state = this._documents.state;
        if (state.explorerView !== 'catalog') return;
        if (state.searchMode === 'files') return;
        const catalogId = this._activeCatalogId();
        const query = typeof state.searchQuery === 'string' ? state.searchQuery.trim() : '';
        if (!catalogId || query.length === 0) return;
        if (this._searchTimer !== undefined) return;
        const selected = state.selectedFileIds;
        const catalogOptions = {
            ...(state.searchMode === 'semantic' ? this._activeCatalogSearchOptions() : {}),
            match_mode: state.searchMode,
            ...(selected.length ? { file_ids: selected } : {}),
        };
        const key = `${catalogId}|${query}|${JSON.stringify(catalogOptions)}`;
        if (key === this._lastContentSearchKey) return;
        this._lastContentSearchKey = key;
        this._catalogRagSearch.run({
            catalog_id: catalogId,
            query,
            limit: 20,
            ...catalogOptions,
        });
    }

    private _activeCatalogSearchOptions() {
        const catalogId = this._activeCatalogId();
        if (!catalogId) {
            return {};
        }
        const catalogs = this._catalogItems();
        const active = catalogs.find((item: Record<string, unknown>) => item.catalog_id === catalogId);
        if (active === undefined) return {};
        const options = active.rag_index_search_options;
        if (!isPlainRecord(options)) return {};
        return options;
    }

    private _contentSearchItems(): OfficeDocumentItem[] {
        return officeDocumentList(this._catalogRagSearch.lastResult);
    }

    private _showContentResults() {
        const state = this._documents.state;
        if (state.explorerView !== 'catalog') return false;
        if (state.searchMode === 'files') return false;
        return typeof state.searchQuery === 'string' && state.searchQuery.trim().length > 0;
    }

    private _catalogItems(): readonly Record<string, unknown>[] {
        return this._catalogs.items;
    }

    private _activeCatalogId() {
        const state = this._documents.state;
        if (typeof state.activeCatalogId === 'string' && state.activeCatalogId.length > 0) {
            return state.activeCatalogId;
        }
        return '';
    }

    private _isNamespaceRoot() {
        return this._documents.state.explorerView === 'catalog' && this._activeCatalogId().length === 0;
    }

    private _activeCatalogTitle() {
        const id = this._activeCatalogId();
        if (!id) {
            return this.t('nav.allDocuments');
        }
        const hit = this._catalogItems().find((c: Record<string, unknown>) => c.catalog_id === id);
        return hit ? hit.title : this.t('list.catalogUnknown');
    }

    private _ensureActiveCatalog() {
        if (this._catalogs.loading) return;
        const cats = this._catalogItems();
        const active = this._documents.state.activeCatalogId;
        if (typeof active !== 'string' || active.length === 0) {
            return;
        }
        const query = this._explorerQuery();
        if (query.catalogId.length > 0 && query.catalogId === active) {
            return;
        }
        const exists = cats.some((c: Record<string, unknown>) => c.catalog_id === active);
        if (exists) return;
        this._documents.setActiveCatalog({ catalogId: null });
        this._documents.setFilterCatalogs({ catalogIds: [] });
    }

    private _childCatalogsAtCurrentLevel() {
        if (this._documents.state.explorerView !== 'catalog') return [];
        const catalogId = this._activeCatalogId();
        return this._catalogItems().filter((catalog: Record<string, unknown>) => {
            const parentId = typeof catalog.parent_catalog_id === 'string' ? catalog.parent_catalog_id : '';
            return parentId === catalogId;
        });
    }

    private _visibleChildCatalogs() {
        const children = this._childCatalogsAtCurrentLevel();
        const rawQuery = this._documents.state.searchQuery;
        const query = typeof rawQuery === 'string' ? rawQuery.trim().toLowerCase() : '';
        const matched = query.length === 0
            ? children
            : children.filter((catalog: Record<string, unknown>) => typeof catalog.title === 'string' && catalog.title.toLowerCase().includes(query));
        if (matched.length < 2) {
            return matched;
        }
        const locale = this._localeSel.value;
        if (typeof locale !== 'string' || locale.length === 0) {
            throw new Error('OfficeDocumentsExplorerPage: i18n locale required');
        }
        const direction = this._documents.state.sortDir === 'asc' ? 1 : -1;
        return [...matched].sort((left: Record<string, unknown>, right: Record<string, unknown>) => (
            direction * String(left.title).localeCompare(String(right.title), locale, { sensitivity: 'base' })
        ));
    }

    private _catalogSizeLabel(catalog: Record<string, unknown>) {
        if (typeof catalog.file_count !== 'number') {
            throw new Error('OfficeDocumentsExplorerPage: catalog.file_count required');
        }
        return this.t('catalogs.fileCount', { count: String(catalog.file_count) });
    }

    private _catalogItemKey(catalog: Record<string, unknown>) {
        return `catalog:${catalog.catalog_id}`;
    }

    private _subcatalogCount(catalogId: string) {
        return this._catalogItems().filter((catalog: Record<string, unknown>) => catalog.parent_catalog_id === catalogId).length;
    }

    private _catalogById(catalogId: string) {
        return this._catalogItems().find((catalog: Record<string, unknown>) => catalog.catalog_id === catalogId);
    }

    private _catalogAncestorChain(catalogId: string) {
        const cats = this._catalogItems();
        const byId = new Map(cats.map((catalog: Record<string, unknown>) => [catalog.catalog_id as string, catalog]));
        const chain: Array<Record<string, unknown>> = [];
        let currentId = catalogId;
        const visited = new Set();
        while (typeof currentId === 'string' && currentId.length > 0) {
            if (visited.has(currentId)) break;
            visited.add(currentId);
            const catalog = byId.get(currentId);
            if (!catalog) break;
            chain.unshift(catalog);
            currentId = typeof catalog.parent_catalog_id === 'string' ? catalog.parent_catalog_id : '';
        }
        return chain;
    }

    private _buildBreadcrumbs(): Array<Record<string, unknown>> {
        if (this._documents.state.explorerView !== 'catalog') return [];
        const catalogId = this._activeCatalogId();
        const crumbs: Array<Record<string, unknown>> = [{
            id: 'namespace-root',
            type: 'root',
            label: this.t('nav.allDocuments'),
            ariaLabel: this.t('breadcrumbs.root'),
            catalogId: null,
            current: catalogId.length === 0,
        }];
        for (const catalog of this._catalogAncestorChain(catalogId)) {
            crumbs.push({
                id: catalog.catalog_id,
                type: 'catalog',
                label: catalog.title,
                catalogId: catalog.catalog_id,
                current: false,
            });
        }
        if (crumbs.length > 1) {
            const lastCrumb = crumbs[crumbs.length - 1];
            const firstCrumb = crumbs[0];
            if (lastCrumb === undefined || firstCrumb === undefined) {
                throw new Error('documents explorer: breadcrumb missing');
            }
            lastCrumb.current = true;
            firstCrumb.current = false;
        }
        return crumbs;
    }

    private _goToNamespaceRoot() {
        this._documents.setExplorerView({ explorerView: 'catalog' });
        this._documents.setActiveCatalog({ catalogId: null });
        this._documents.setFilterCatalogs({ catalogIds: [] });
        this._documents.clearFileSelection(null);
        this._lastLoadKey = '';
        this._maybeReloadDocs();
    }

    private _maybeReloadDocs() {
        const state = this._documents.state;
        if (this._showContentResults()) {
            return;
        }
        const explorerView = state.explorerView;
        if (explorerView === 'deleted') {
            const key = `deleted|${this._documents.state.searchQuery}`;
            if (key === this._lastLoadKey) return;
            this._lastLoadKey = key;
            this._deleted.run(null);
            return;
        }
        if (this._catalogs.loading) return;
        if (explorerView === 'recent' || explorerView === 'starred') {
            const ids = explorerView === 'recent'
                ? this._documents.state.recentFileIds
                : this._documents.state.starredFileIds;
            const catalogIds = this._catalogItems()
                .map((catalog: Record<string, unknown>) => catalog.catalog_id)
                .filter((id): id is string => typeof id === 'string' && id.length > 0);
            const key = `${explorerView}|${stringList(ids).join(',')}|${catalogIds.join(',')}|${this._documents.state.searchQuery}`;
            if (key === this._lastLoadKey) return;
            this._lastLoadKey = key;
            if (catalogIds.length === 0) return;
            this._documents.run(buildDocumentsListPayload(state, catalogIds));
            return;
        }
        const catalogId = this._activeCatalogId();
        if (!catalogId) {
            const key = [
                explorerView,
                'root',
                state.searchQuery,
                state.sortKey,
                state.sortDir,
            ].join('|');
            if (key === this._lastLoadKey) return;
            this._lastLoadKey = key;
            return;
        }
        const key = [
            explorerView,
            catalogId,
            state.searchQuery,
            state.sortKey,
            state.sortDir,
        ].join('|');
        if (key === this._lastLoadKey) return;
        this._lastLoadKey = key;
        this._documents.run(buildDocumentsListPayload(state, [catalogId]));
    }

    private _visibleDocuments(): OfficeDocumentItem[] {
        const state = this._documents.state;
        if (state.explorerView === 'deleted') {
            return officeDocumentList(this._deleted.lastResult);
        }
        if (this._isNamespaceRoot()) {
            return [];
        }
        let docs = documentItems(state.items);
        if (state.explorerView === 'recent') {
            const order = new Map(
                stringList(state.recentFileIds).map((id, index) => [id, index]),
            );
            docs = docs.filter((doc: OfficeDocumentItem) => order.has(documentFileId(doc)));
            docs.sort((a: OfficeDocumentItem, b: OfficeDocumentItem) => recentOrderIndex(order, documentFileId(a)) - recentOrderIndex(order, documentFileId(b)));
        }
        if (state.explorerView === 'starred') {
            const starred = new Set(stringList(state.starredFileIds));
            docs = docs.filter((doc: OfficeDocumentItem) => starred.has(documentFileId(doc)));
        }
        return docs;
    }

    private _pageTitle() {
        const view = this._documents.state.explorerView;
        if (view === 'recent') return this.t('nav.recent');
        if (view === 'starred') return this.t('nav.starred');
        if (view === 'deleted') return this.t('nav.deleted');
        if (view === 'shared') return this.t('nav.shared');
        return this._activeCatalogTitle();
    }

    private _onCatalogSelect(e: CustomEvent<{ catalogId?: unknown }> | { detail: { catalogId?: unknown } }) {
        const catalogId = e.detail && e.detail.catalogId;
        if (typeof catalogId !== 'string') return;
        this._documents.setExplorerView({ explorerView: 'catalog' });
        this._documents.setActiveCatalog({ catalogId });
        this._documents.setFilterCatalogs({ catalogIds: [catalogId] });
        this._documents.setCatalogExpanded({ catalogId, expanded: true });
        this._documents.clearFileSelection(null);
        this._lastLoadKey = '';
        this._maybeReloadDocs();
    }

    private _onSubcatalogOpen(catalogId: string) {
        this._onCatalogSelect({ detail: { catalogId } });
    }

    private _onBreadcrumbNavigate(e: CustomEvent<{ crumb?: unknown }>) {
        const crumb = e.detail && e.detail.crumb;
        if (!isPlainRecord(crumb)) return;
        if (crumb.type === 'root') {
            this._goToNamespaceRoot();
            return;
        }
        if (crumb.type === 'catalog') {
            this._onCatalogSelect({ detail: { catalogId: crumb.catalogId } });
        }
    }

    private _onCatalogEdit(catalog: Record<string, unknown>) {
        this.openModal('office.catalog_edit', {
            catalogId: catalog.catalog_id,
            title: catalog.title,
            companyVisible: Boolean(catalog.company_visible),
        });
    }

    private _onCatalogMembers(catalog: Record<string, unknown>) {
        this.openModal('office.catalog_members', {
            catalogId: catalog.catalog_id,
            catalogTitle: catalog.title,
            companyVisible: Boolean(catalog.company_visible),
        });
    }

    private _onCatalogCreateSubcatalog(catalog: Record<string, unknown>) {
        this.openModal('office.catalog_create', {
            parentCatalogId: catalog.catalog_id,
        });
    }

    private async _onCatalogDelete(catalog: Record<string, unknown>) {
        const ok = await platformConfirm(
            this.t('catalogs.deleteConfirm', { title: String(catalog.title) }),
            {
                title: this.t('catalogs.deleteConfirmTitle'),
                variant: 'danger',
                confirmText: this.t('list.delete'),
                cancelText: this.t('document_upload_modal.cancel'),
                confirmVariant: 'danger',
            },
        );
        if (ok !== true) return;
        await this._catalogs.remove(catalog.catalog_id as string);
        if (this._documents.state.selectedCatalogId === catalog.catalog_id) {
            this._documents.setSelectedCatalog({ catalogId: null });
        }
        this._lastLoadKey = '';
        this._ensureActiveCatalog();
        this._maybeReloadDocs();
    }

    private _onSearchChange(e: CustomEvent<{ searchQuery?: unknown }>) {
        const searchQuery = e.detail && typeof e.detail.searchQuery === 'string'
            ? e.detail.searchQuery
            : '';
        this._documents.setSearchQuery({ searchQuery });
        window.clearTimeout(this._searchTimer);
        this._searchTimer = window.setTimeout(() => {
            this._searchTimer = undefined;
            const state = this._documents.state;
            if (state.searchMode !== 'files' && state.explorerView === 'catalog') {
                this._lastContentSearchKey = '';
                this._maybeRunContentSearch();
                return;
            }
            this._lastLoadKey = '';
            this._maybeReloadDocs();
        }, SEARCH_DEBOUNCE_MS);
    }

    private _onSearchModeChange(e: CustomEvent<{ searchMode?: unknown }>) {
        const searchMode = e.detail && e.detail.searchMode;
        if (searchMode !== 'files' && searchMode !== 'literal' && searchMode !== 'semantic') return;
        if (searchMode === 'semantic' && !this._semanticSearchAvailable()) return;
        const state = this._documents.state;
        if (state.searchMode === 'files' && searchMode !== 'files' && state.selectedFileIds.length) {
            const ids = this._checkedIds(this._visibleDocuments());
            if (ids.size !== state.selectedFileIds.length) this._documents.setFileSelection({ fileIds: [...ids] });
        }
        this._documents.setSearchMode({ searchMode });
        this._lastLoadKey = '';
        this._lastContentSearchKey = '';
        if (searchMode !== 'files') {
            this._maybeRunContentSearch();
            return;
        }
        this._maybeReloadDocs();
    }

    private _onContentResultOpen(e: CustomEvent<{ fileId?: unknown }>) {
        const fileId = e.detail && typeof e.detail.fileId === 'string' ? e.detail.fileId : '';
        if (fileId.length === 0) return;
        this._onOpenDocument(fileId);
    }

    private _onViewChange(e: CustomEvent<{ viewMode?: unknown }>) {
        const viewMode = e.detail && e.detail.viewMode;
        if (viewMode !== 'list' && viewMode !== 'grid') return;
        this._documents.setViewMode({ viewMode });
        this._persistViewMode(viewMode);
    }

    private _onSortChange(e: CustomEvent<{ sortKey?: unknown; sortDir?: unknown }>) {
        const sortKey = e.detail && e.detail.sortKey;
        const sortDir = e.detail && e.detail.sortDir;
        this._documents.setSort({ sortKey, sortDir });
        this._lastLoadKey = '';
        this._maybeReloadDocs();
    }

    private _openCreateEmpty() {
        const catalogId = this._activeCatalogId();
        if (!catalogId) {
            throw new Error('OfficeDocumentsExplorerPage: catalog required to create a file');
        }
        this.openModal('office.document_create_empty', {
            catalogId,
            openAfterCreate: true,
        });
    }

    private _openUploadModal(files: File[] = []) {
        if (this._actionsDisabled()) return;
        const catalogId = this._activeCatalogId();
        if (!catalogId) throw new Error('OfficeDocumentsExplorerPage: catalog required to upload a file');
        this.openModal('office.document_upload', { catalogId, initialFiles: files });
    }

    private _onFileDragStart(e: DragEvent, doc: OfficeDocumentItem) {
        if (!e.dataTransfer) return;
        e.dataTransfer.setData('application/x-office-file-id', documentFileId(doc));
        e.dataTransfer.effectAllowed = 'move';
    }

    private _isOfficeFileDrag(dataTransfer: DataTransfer | null | undefined) {
        if (!dataTransfer || !dataTransfer.types) {
            return false;
        }
        return Array.from(dataTransfer.types).includes('application/x-office-file-id');
    }

    private _onDragOver(e: DragEvent) {
        if (this._isOfficeFileDrag(e.dataTransfer)) {
            return;
        }
        if (this._actionsDisabled()) {
            return;
        }
        e.preventDefault();
        this._dragOver = true;
    }

    private _onDragLeave(e: DragEvent) {
        e.preventDefault();
        this._dragOver = false;
    }

    private _onDrop(e: DragEvent) {
        e.preventDefault();
        this._dragOver = false;
        if (this._isOfficeFileDrag(e.dataTransfer)) {
            return;
        }
        if (e.dataTransfer?.files.length) this._openUploadModal(Array.from(e.dataTransfer.files));
    }

    private _onCatalogDrop(e: CustomEvent<{ nativeEvent?: DragEvent }>, catalog: Record<string, unknown>) {
        const native = e.detail && e.detail.nativeEvent;
        const dataTransfer = native && native.dataTransfer ? native.dataTransfer : null;
        const fileId = dataTransfer ? dataTransfer.getData('application/x-office-file-id') : '';
        if (typeof fileId !== 'string' || fileId.length === 0) {
            return;
        }
        this._move.run({ file_id: fileId, catalog_id: catalog.catalog_id as string });
    }

    private _docByFileId(fileId: string): OfficeDocumentItem | undefined {
        return this._visibleDocuments().find(doc => doc.file_id === fileId);
    }

    private _onOpenDocument(fileId: string) {
        if (typeof fileId !== 'string' || fileId.length === 0) return;
        if (this._documents.state.explorerView === 'deleted') return;
        const doc = this._docByFileId(fileId);
        if (doc && doc.file_availability === 'missing') {
            this.toast(this.t('list.fileMissingOpenBlocked'), { type: 'warning' });
            return;
        }
        const entry = this.fileEntry(fileId);
        const companyId = this._companyId();
        const offset = entry && this.area ? entry.getBoundingClientRect().top - this.area.getBoundingClientRect().top : 0;
        this._documents.recordRecentOpen({
            fileId, offset, companyId, namespace: getActivePlatformNamespaceName(companyId),
            routeKey: this.getCurrentRouteKey() === 'documents_recent' ? 'documents_recent' : 'documents_list',
        });
        this.navigate('document_editor', { fileId });
    }

    private _isFileMissing(doc: OfficeDocumentItem | null | undefined) {
        return Boolean(doc && doc.file_availability === 'missing');
    }

    private _docTypeLabel(doc: OfficeDocumentItem) {
        if (this._isFileMissing(doc)) {
            return this.t('list.fileMissing');
        }
        return this.t(`list.docType.${doc.file_category}`);
    }

    private _onSelectDocument(fileId: string) {
        this._documents.setSelectedFile({ fileId });
    }

    private _onSelectCatalog(catalogId: string) {
        this._documents.setSelectedCatalog({ catalogId });
    }

    private _selectedCatalog() {
        const catalogId = this._documents.state.selectedCatalogId;
        if (typeof catalogId !== 'string' || catalogId.length === 0) {
            return null;
        }
        const catalog = this._catalogById(catalogId);
        return catalog ? catalog : null;
    }

    private _checkedIds(docs: readonly OfficeDocumentItem[]): Set<string> {
        const selected = new Set(this._documents.state.selectedFileIds);
        return new Set(docs.map(documentFileId).filter(id => selected.has(id)));
    }

    private _onEntryCheck(e: CustomEvent<{ itemKey: string; selected: boolean }>) {
        const { itemKey, selected } = e.detail;
        const docs = this._visibleDocuments();
        if (!docs.some(doc => doc.file_id === itemKey)) return;
        const ids = this._checkedIds(docs);
        if (ids.has(itemKey) === selected) return;
        if (selected) ids.add(itemKey);
        else ids.delete(itemKey);
        this._documents.setFileSelection({ fileIds: [...ids] });
    }

    private _onSelectAllToggle(e: CustomEvent<{ selected: boolean }>) {
        const fileIds = e.detail.selected ? this._visibleDocuments().map(documentFileId) : [];
        this._documents.setFileSelection({ fileIds });
    }

    private async _onRenameDocument(doc: OfficeDocumentItem | null | undefined) {
        if (!doc) return;
        this.openModal('office.document_rename', {
            fileId: doc.file_id,
            currentTitle: doc.title,
        });
    }

    private async _onDeleteDocument(doc: OfficeDocumentItem | null | undefined, fromSelection = false) {
        if (!doc) return;
        const view = this._documents.state.explorerView;
        const company = this._companyId();
        const catalog = this._activeCatalogId();
        const isDeletedView = view === 'deleted';
        const operation = isDeletedView ? this._permanentDelete : this._remove;
        if (operation.busy) return;
        const sameScope = () => this.isConnected && this._companyId() === company
            && this._documents.state.explorerView === view && this._activeCatalogId() === catalog;
        const ok = await platformConfirm(
            isDeletedView
                ? this.t('trash.permanentConfirm', { title: doc.title === undefined || doc.title === null ? '' : doc.title })
                : this.t('list.deleteConfirm', { title: doc.title === undefined || doc.title === null ? '' : doc.title }),
            {
                title: isDeletedView ? this.t('trash.permanentConfirmTitle') : this.t('list.deleteConfirmTitle'),
                variant: 'danger',
                confirmText: isDeletedView ? this.t('trash.deletePermanent') : this.t('list.delete'),
                cancelText: this.t('document_upload_modal.cancel'),
                confirmVariant: 'danger',
            },
        );
        if (ok !== true || !sameScope() || operation.busy) return;
        if (fromSelection && !this._checkedIds(this._visibleDocuments()).has(doc.file_id)) return;
        await operation.run({ file_id: doc.file_id });
    }

    private async _onShareDocument(doc: OfficeDocumentItem | null | undefined) {
        if (!doc) return;
        this.openModal('office.access', {
            resourceKind: 'binding',
            resourceId: doc.file_id,
            resourceTitle: doc.title,
        });
    }

    private _onCatalogAccess(catalog: Record<string, unknown>) {
        if (!catalog) return;
        this.openModal('office.access', {
            resourceKind: 'catalog',
            resourceId: catalog.catalog_id,
            resourceTitle: catalog.title,
        });
    }

    private _onCatalogRag(catalog: Record<string, unknown> | null | undefined) {
        if (!catalog) return;
        this.openModal('office.catalog_rag', {
            catalogId: catalog.catalog_id,
            catalogTitle: catalog.title,
        });
    }

    private _handleCatalogAction(action: unknown, catalog: Record<string, unknown> | null | undefined) {
        if (!catalog || typeof action !== 'string') {
            return;
        }
        if (action === 'open') this._onSubcatalogOpen(catalog.catalog_id as string);
        if (action === 'edit') this._onCatalogEdit(catalog);
        if (action === 'access') this._onCatalogAccess(catalog);
        if (action === 'members') this._onCatalogMembers(catalog);
        if (action === 'rag') this._onCatalogRag(catalog);
        if (action === 'create-subcatalog') this._onCatalogCreateSubcatalog(catalog);
        if (action === 'delete') void this._onCatalogDelete(catalog);
    }

    private _onFileAction(e: CustomEvent<{ action?: unknown }>, doc: OfficeDocumentItem) {
        const action = e.detail && e.detail.action;
        if (action === 'delete') {
            void this._onDeleteDocument(doc);
            return;
        }
        if (this._documents.state.explorerView === 'deleted') {
            if (action === 'restore' && !this._restore.busy) this._restore.run({ file_id: doc.file_id });
            return;
        }
        if (this._isFileMissing(doc)) return;
        if (action === 'open') this._onOpenDocument(documentFileId(doc));
        if (action === 'rename') void this._onRenameDocument(doc);
        if (action === 'share') void this._onShareDocument(doc);
        if (action === 'toggle-starred') this._documents.toggleStarred({ fileId: doc.file_id });
    }

    private _formatDate(iso: unknown) {
        const locale = this._localeSel.value;
        if (typeof locale !== 'string' || locale.length === 0) {
            throw new Error('OfficeDocumentsExplorerPage: i18n locale required');
        }
        return formatPlatformDateTime(iso as string | number | Date, locale);
    }

    private _tableColumns() {
        return [
            { key: 'title', label: this.t('list.colTitle'), sortable: true },
            { key: 'file_size', label: this.t('list.colSize'), sortable: true, hideMobile: true },
            { key: 'updated_at', label: this.t('list.colUpdated'), sortable: true, hideMobile: true },
            { key: 'file_expires_at', label: this.t('list.colRetention'), hideMobile: true },
            { key: 'created_by', label: this.t('list.colAuthor'), hideMobile: true },
            { key: 'file_category', label: this.t('list.colType'), hideMobile: true },
        ];
    }

    private _retentionLabel(doc: OfficeDocumentItem) {
        const locale = this._localeSel.value;
        if (typeof locale !== 'string' || locale.length === 0) {
            throw new Error('OfficeDocumentsExplorerPage: i18n locale required');
        }
        if (this._isFileMissing(doc)) {
            return '—';
        }
        const expiresAt = doc.file_expires_at;
        const remaining = formatFileRetentionRemaining(expiresAt as string | null | undefined, locale);
        if (remaining === 'permanent') {
            return this.t('list.retentionPermanent');
        }
        if (remaining === 'expired') {
            return this.t('list.retentionExpired');
        }
        return remaining;
    }

    private _openMobileCatalogPicker() {
        this.openBottomSheet('office.catalog_picker');
    }

    private _renderCatalogKebab(catalog: Record<string, unknown>) {
        return html`
            <office-entry-actions-menu slot="actions" .catalog=${catalog}
                entry-label=${catalog.title}
                ?has-child-catalogs=${this._subcatalogCount(catalog.catalog_id as string) > 0}
                @action=${(e: CustomEvent<{ action?: unknown }>) => this._handleCatalogAction(e.detail.action, catalog)}
            ></office-entry-actions-menu>
        `;
    }

    private _renderFileActions(doc: OfficeDocumentItem) {
        return html`
            <office-entry-actions-menu slot="actions" entry-label=${doc.title}
                ?deleted=${this._documents.state.explorerView === 'deleted'}
                ?file-missing=${this._isFileMissing(doc)}
                @action=${(e: CustomEvent<{ action?: unknown }>) => this._onFileAction(e, doc)}
            ></office-entry-actions-menu>
        `;
    }

    private _renderCatalogRow(catalog: Record<string, unknown>) {
        const state = this._documents.state;
        const ragHint = catalog.rag_index_enabled === true;
        return html`
            <platform-file-row
                action="browse"
                item-kind="catalog"
                item-key=${this._catalogItemKey(catalog)}
                ?data-remote-change=${this.changes.has(this._catalogItemKey(catalog))}
                file-name=${catalog.title as string}
                size-label=${this._catalogSizeLabel(catalog)}
                date-label="—"
                retention-label="—"
                type-label=${this.t('list.docType.catalog')}
                author-user-id=${catalog.owner_user_id as string}
                hint-icon=${ragHint ? 'search' : ''}
                hint-icon-label=${ragHint ? this.t('catalog_context_menu.rag') : ''}
                ?selected=${state.selectedCatalogId === catalog.catalog_id}
                @open=${() => this._onSelectCatalog(catalog.catalog_id as string)}
                @activate=${() => this._onSubcatalogOpen(catalog.catalog_id as string)}
                @row-drop=${(e: CustomEvent<{ nativeEvent?: DragEvent }>) => this._onCatalogDrop(e, catalog)}
            >
                ${this._renderCatalogKebab(catalog)}
            </platform-file-row>
        `;
    }

    private _renderCatalogCard(catalog: Record<string, unknown>) {
        const state = this._documents.state;
        const ragHint = catalog.rag_index_enabled === true;
        return html`
            <platform-file-card
                action="browse"
                item-kind="catalog"
                item-key=${this._catalogItemKey(catalog)}
                ?data-remote-change=${this.changes.has(this._catalogItemKey(catalog))}
                file-name=${catalog.title as string}
                size-label=${this._catalogSizeLabel(catalog)}
                type-label=${this.t('list.docType.catalog')}
                hint-icon=${ragHint ? 'search' : ''}
                hint-icon-label=${ragHint ? this.t('catalog_context_menu.rag') : ''}
                ?selected=${state.selectedCatalogId === catalog.catalog_id}
                @open=${() => this._onSelectCatalog(catalog.catalog_id as string)}
                @activate=${() => this._onSubcatalogOpen(catalog.catalog_id as string)}
                @row-drop=${(e: CustomEvent<{ nativeEvent?: DragEvent }>) => this._onCatalogDrop(e, catalog)}
            >
                ${this._renderCatalogKebab(catalog)}
            </platform-file-card>
        `;
    }

    private _renderList(docs: OfficeDocumentItem[], checked: ReadonlySet<string>) {
        const state = this._documents.state;
        const selectedCount = checked.size;
        const childCatalogs = this._visibleChildCatalogs();
        return html`
            <platform-file-table
                .columns=${this._tableColumns()}
                sort-key=${state.sortKey}
                sort-dir=${state.sortDir}
                ?selectable=${docs.length > 0}
                .allSelected=${docs.length > 0 && selectedCount === docs.length}
                .someSelected=${selectedCount > 0 && selectedCount < docs.length}
                aria-label=${this.t('list.tableAria')}
                @sort-change=${this._onSortChange}
                @select-all-toggle=${this._onSelectAllToggle}
            >
                ${repeat(childCatalogs, (catalog: Record<string, unknown>) => this._catalogItemKey(catalog), (catalog: Record<string, unknown>) => this._renderCatalogRow(catalog))}
                ${repeat(docs, (doc: OfficeDocumentItem) => doc.file_id, (doc: OfficeDocumentItem) => html`
                    <platform-file-row
                        action="browse"
                        item-key=${doc.file_id}
                        ?data-remote-change=${this.changes.has(doc.file_id)}
                        file-name=${doc.title}
                        file-size=${doc.file_size}
                        date-label=${this._formatDate(doc.updated_at)}
                        retention-label=${this._retentionLabel(doc)}
                        type-label=${this._docTypeLabel(doc)}
                        author-user-id=${doc.created_by_user_id}
                        index-status=${typeof doc.rag_index_status === 'string' ? doc.rag_index_status : ''}
                        index-status-label=${this._ragIndexStatusLabel(doc.rag_index_status)}
                        ?selected=${state.selectedFileId === doc.file_id}
                        selectable
                        ?checked=${checked.has(doc.file_id)}
                        @select-toggle=${this._onEntryCheck}
                        ?draggable=${state.explorerView !== 'deleted' && !this._isFileMissing(doc)}
                        @row-dragstart=${(e: CustomEvent<{ nativeEvent?: DragEvent }>) => {
                            const nativeEvent = e.detail.nativeEvent;
                            if (nativeEvent === undefined) {
                                throw new Error('documents explorer: drag event missing');
                            }
                            this._onFileDragStart(nativeEvent, doc);
                        }}
                        @open=${() => this._onSelectDocument(documentFileId(doc))}
                        @activate=${() => this._onOpenDocument(documentFileId(doc))}
                    >
                        ${this._renderFileActions(doc)}
                    </platform-file-row>
                `)}
            </platform-file-table>
        `;
    }

    private _renderGrid(docs: OfficeDocumentItem[], checked: ReadonlySet<string>) {
        const state = this._documents.state;
        const childCatalogs = this._visibleChildCatalogs();
        return html`
            <div class="grid" aria-label=${this.t('list.cardsAria')}>
                ${repeat(childCatalogs, (catalog: Record<string, unknown>) => this._catalogItemKey(catalog), (catalog: Record<string, unknown>) => this._renderCatalogCard(catalog))}
                ${repeat(docs, (doc: OfficeDocumentItem) => doc.file_id, (doc: OfficeDocumentItem) => html`
                    <platform-file-card
                        action="browse"
                        item-key=${doc.file_id}
                        ?data-remote-change=${this.changes.has(doc.file_id)}
                        file-name=${doc.title}
                        file-size=${doc.file_size}
                        date-label=${this._formatDate(doc.updated_at)}
                        retention-label=${this._retentionLabel(doc)}
                        type-label=${this._docTypeLabel(doc)}
                        index-status=${typeof doc.rag_index_status === 'string' ? doc.rag_index_status : ''}
                        index-status-label=${this._ragIndexStatusLabel(doc.rag_index_status)}
                        ?selected=${state.selectedFileId === doc.file_id}
                        selectable
                        ?checked=${checked.has(doc.file_id)}
                        @select-toggle=${this._onEntryCheck}
                        @open=${() => this._onSelectDocument(documentFileId(doc))}
                        @activate=${() => this._onOpenDocument(documentFileId(doc))}
                    >
                        ${this._renderFileActions(doc)}
                    </platform-file-card>
                `)}
            </div>
        `;
    }

    private _renderEmptyCatalogs(atRoot: boolean) {
        return html`
            <platform-empty-state icon="folder"
                .title=${atRoot ? this.t('explorer.rootEmptyTitle') : this.t('list.noCatalogsStateTitle')}
                .hint=${atRoot ? this.t('explorer.rootEmptyHint') : this.t('list.noCatalogsStateHint')}
            >
                <platform-button variant="primary" icon="plus" aria-label=${this.t('catalogs.create')}
                    @click=${() => this.openModal('office.catalog_create')}></platform-button>
            </platform-empty-state>
        `;
    }

    private _renderEmptyNoDocuments() {
        if (this._documents.state.explorerView === 'deleted') {
            return this._deleted.error
                ? html`<platform-empty-state icon="warning" title=${this.t('list.loadError')}></platform-empty-state>`
                : html`<platform-empty-state icon="trash" title=${this.t('trash.empty')}></platform-empty-state>`;
        }
        return html`
            <div class="dropzone-panel ${this._dragOver ? 'drag-over' : ''}">
                <div class="dropzone-icon"><platform-icon name="cloud" size="64"></platform-icon></div>
                <div class="dropzone-title">${this.t('list.emptyStateTitle')}</div>
                <div class="dropzone-hint">${this.t('explorer.emptyDropHint')}</div>
                <div class="dropzone-actions">
                    <button class="btn btn-primary" type="button"
                            ?disabled=${this._actionsDisabled()}
                            @click=${() => this._openUploadModal()}>
                        ${this.t('list.upload')}
                    </button>
                    <button class="btn" type="button"
                            ?disabled=${this._actionsDisabled()}
                            @click=${this._openCreateEmpty}>
                        ${this.t('list.newEmpty')}
                    </button>
                </div>
            </div>
        `;
    }

    private _actionsDisabled() {
        const status = this._integration.lastResult;
        const integrationConfigured = isPlainRecord(status) ? status.configured === true : status == null;
        return !integrationConfigured || this._documents.state.explorerView !== 'catalog' || !this._activeCatalogId();
    }

    private async _searchInSelection() {
        const ids = this._checkedIds(this._visibleDocuments());
        if (!ids.size) return;
        this._documents.setFileSelection({ fileIds: [...ids] });
        this._documents.setSearchQuery({ searchQuery: '' });
        this._documents.setSearchMode({ searchMode: 'literal' });
        this._lastContentSearchKey = '';
        await this.updateComplete;
        const field = this.renderRoot.querySelector('office-file-toolbar')?.shadowRoot?.querySelector('.search-field');
        if (field?.shadowRoot) deepFindFocusable(field.shadowRoot)?.focus();
    }

    private _renderBulkBar(selectedCount: number) {
        if (selectedCount === 0) return '';
        const state = this._documents.state;
        const inCatalog = state.explorerView === 'catalog' && this._activeCatalogId();
        const scoped = inCatalog && state.searchMode !== 'files';
        if (this._showContentResults() && !scoped) return '';
        return html`
            <div class="bulk-bar">
                <span>${this.t(scoped ? 'bulk.scope' : 'bulk.selected', { count: selectedCount })}</span>
                <div class="bulk-actions">
                    ${scoped ? html`
                        <button class="btn btn-secondary" type="button" @click=${() => this._documents.setFileSelection({ fileIds: [] })}>
                            ${this.t('bulk.wholeFolder')}
                        </button>
                    ` : html`
                        ${inCatalog ? html`
                            <button class="btn btn-secondary" type="button" @click=${this._searchInSelection}>
                                ${this.t('bulk.search')}
                            </button>
                        ` : nothing}
                        <button class="btn btn-danger" type="button"
                            ?disabled=${this._remove.busy || this._permanentDelete.busy} @click=${this._bulkDelete}>
                            ${state.explorerView === 'deleted' ? this.t('trash.deletePermanent') : this.t('list.delete')}
                        </button>
                    `}
                </div>
            </div>
        `;
    }

    private async _bulkDelete() {
        const view = this._documents.state.explorerView;
        const company = this._companyId();
        const ids = this._checkedIds(this._visibleDocuments());
        for (const id of ids) {
            if (!this.isConnected || this._companyId() !== company || view !== this._documents.state.explorerView) return;
            const visible = this._visibleDocuments();
            if (!this._checkedIds(visible).has(id)) continue;
            await this._onDeleteDocument(visible.find(doc => doc.file_id === id), true);
        }
    }

    override render(): TemplateResult {
        const cats = this._catalogItems();
        const noCatalogs = !this._catalogs.loading && cats.length === 0;
        const state = this._documents.state;
        const docs = this._visibleDocuments();
        const trash = state.explorerView === 'deleted';
        const company = this._companyId();
        const scope = JSON.stringify([company, company && getActivePlatformNamespaceName(company), trash]);
        if (trash) {
            if (!this._deleted.busy && !this._deleted.error && this._deleted.lastResult !== null) {
                this.changes.observe(scope, docs, doc => doc.file_id, doc => doc.title ?? '');
            }
        } else if (this._catalogs.state.lastListQuery && !this._catalogs.loading && !this._catalogs.refreshing && !this._catalogs.error) {
            this.changes.observe(scope, cats, catalog => this._catalogItemKey(catalog), catalog => String(catalog.title));
        }
        const actionsDisabled = this._actionsDisabled();
        // Spinner только при первой загрузке пустого списка — soft-refresh не прячет таблицу.
        const selectedDoc = docs.find(doc => doc.file_id === state.selectedFileId) ?? null;
        const selectedCatalog = this._selectedCatalog();
        const checked = this._checkedIds(docs);
        const selectedCount = state.searchMode === 'files' ? checked.size : state.selectedFileIds.length;
        const activeCatalog = this._catalogById(this._activeCatalogId());
        const detailsCatalog = selectedCatalog || activeCatalog;
        const breadcrumbs = this._buildBreadcrumbs();
        const childCatalogs = this._visibleChildCatalogs();
        const atRoot = this._isNamespaceRoot();
        const showContentResults = this._showContentResults();
        const semanticSearchAvailable = this._semanticSearchAvailable();
        const docsLoading = state.explorerView === 'deleted'
            ? ((this._deleted.busy || (!this._deleted.error && this._deleted.lastResult === null)) && docs.length === 0)
            : (this._documents.busy && docs.length === 0 && childCatalogs.length === 0);
        const showEmpty = !showContentResults && !docsLoading && docs.length === 0 && childCatalogs.length === 0;
        const subcatalogCount = detailsCatalog ? this._subcatalogCount(detailsCatalog.catalog_id as string) : 0;

        return html`
            <office-integration-banner></office-integration-banner>
            ${this._dragOver ? html`
                <div class="drop-overlay">
                    <div class="drop-overlay-inner">
                        <platform-icon name="cloud" size="40"></platform-icon>
                        <span>${this.t('explorer.dropOverlay')}</span>
                        ${semanticSearchAvailable ? html`<span class="index-cost">${this.t('document_upload_modal.index_cost')}</span>` : nothing}
                    </div>
                </div>
            ` : ''}
            <div class="page-body"
                 @dragover=${this._onDragOver}
                 @dragleave=${this._onDragLeave}
                 @drop=${this._onDrop}>
                ${noCatalogs ? html`
                    <div class="main-pane">
                        <div class="main-toolbar"><page-header .title=${this._pageTitle()}></page-header></div>
                        <div class="main-content">${this._renderEmptyCatalogs(false)}</div>
                    </div>
                ` : html`
                    <div class="main-pane">
                        <div class="main-toolbar">
                            <office-file-toolbar
                                page-title=${this._pageTitle()}
                                search-query=${state.searchQuery}
                                search-mode=${state.searchMode}
                                ?selection-search=${selectedCount > 0 && state.searchMode !== 'files'}
                                ?content-search-available=${state.explorerView === 'catalog' && !atRoot}
                                ?semantic-search-available=${semanticSearchAvailable}
                                .searchOptions=${this._activeCatalogSearchOptions()}
                                view-mode=${state.viewMode}
                                ?actions-disabled=${actionsDisabled}
                                ?show-breadcrumbs=${breadcrumbs.length > 0}
                                .breadcrumbs=${breadcrumbs}
                                @search-change=${this._onSearchChange}
                                @search-mode-change=${this._onSearchModeChange}
                                @view-change=${this._onViewChange}
                                @upload=${() => this._openUploadModal()}
                                @create-empty=${this._openCreateEmpty}
                                @refresh=${() => {
                                    this._lastLoadKey = '';
                                    this._lastContentSearchKey = '';
                                    this._maybeReloadDocs();
                                    this._maybeRunContentSearch();
                                }}
                                @breadcrumb-navigate=${this._onBreadcrumbNavigate}
                            >
                                <button slot="catalog" class="btn mobile-catalog-btn" type="button"
                                    aria-label=${this.t('explorer.catalogPickerTitle')} @click=${this._openMobileCatalogPicker}>
                                    <platform-icon name="folder" size="18"></platform-icon>
                                    <platform-icon name="chevron-down" size="14"></platform-icon>
                                </button>
                            </office-file-toolbar>
                        </div>
                        <div class="main-content">
                            ${this.changes.removalNotice(this.t('list_removed', null, 'platform'))}
                            ${this._renderBulkBar(selectedCount)}
                            <div class="content-row">
                                <div @scroll=${this.rememberScroll} aria-busy=${String(docsLoading)} class="files-area ${showEmpty ? 'dropzone-empty' : ''}">
                                    ${showContentResults ? html`
                                        <office-catalog-semantic-search-results
                                            .items=${this._contentSearchItems()}
                                            ?partial=${isPlainRecord(this._catalogRagSearch.lastResult) && this._catalogRagSearch.lastResult.complete === false}
                                            .query=${state.searchQuery}
                                            ?loading=${this._catalogRagSearch.busy || this._searchTimer !== undefined}
                                            ?failed=${Boolean(this._catalogRagSearch.error)}
                                            .searched=${isPlainRecord(this._catalogRagSearch.lastResult) ? this._catalogRagSearch.lastResult.searched : null}
                                            @result-open=${this._onContentResultOpen}
                                        ></office-catalog-semantic-search-results>
                                    ` : html`
                                        ${docsLoading ? html`<platform-empty-state loading></platform-empty-state>` : ''}
                                        ${showEmpty ? (atRoot ? this._renderEmptyCatalogs(true) : this._renderEmptyNoDocuments()) : ''}
                                        ${!docsLoading && (docs.length > 0 || childCatalogs.length > 0)
                                            ? (state.viewMode === 'grid'
                                                ? this._renderGrid(docs, checked)
                                                : this._renderList(docs, checked))
                                            : ''}
                                    `}
                                </div>
                                ${selectedDoc !== null || selectedCatalog !== null
                                    || (state.explorerView === 'catalog' && activeCatalog != null)
                                    || (atRoot && !selectedCatalog)
                                    ? html`
                                        <office-file-details-panel
                                            .document=${selectedDoc}
                                            .catalog=${activeCatalog}
                                            .selectedCatalog=${selectedCatalog}
                                            catalog-title=${this._activeCatalogTitle()}
                                            subcatalog-count=${subcatalogCount}
                                            explorer-view=${state.explorerView}
                                            ?namespace-root=${atRoot && !selectedCatalog}
                                            ?starred=${Boolean(selectedDoc && selectedDoc.file_id && stringList(state.starredFileIds).includes(selectedDoc.file_id))}
                                            @close=${() => selectedDoc
                                                ? this._documents.setSelectedFile({ fileId: null })
                                                : this._documents.setSelectedCatalog({ catalogId: null })}
                                            @action=${(event: CustomEvent<{ action?: unknown }>) => selectedDoc
                                                ? this._onFileAction(event, selectedDoc)
                                                : this._handleCatalogAction(event.detail.action, detailsCatalog)}
                                        ></office-file-details-panel>
                                    `
                                    : nothing}
                            </div>
                        </div>
                    </div>
                `}
            </div>
        `;
    }
}

customElements.define('office-documents-explorer-page', OfficeDocumentsExplorerPage);
