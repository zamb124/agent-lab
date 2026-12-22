/**
 * NetworkleSidebar — навигация и namespace-селектор сервиса NETWORKLE на event-driven каноне.
 *
 * Namespace-селектор: фабрика `networkle/namespaces`, выбор через `setPlatformNamespaceSelection`.
 * При выбранном конкретном пространстве основное меню — дерево из
 * `networkle_settings.sidebar_navigation`: дети секций заметок / задач / сущностей
 * каждый рендер синхронизируются с каноном (`buildDefaultSidebarNav`), чтобы
 * новые типы и иерархия `parent_type_id` не терялись в старом снимке.
 * Порядок «Все …» — `ensureNetworkleSidebarNavAllLeavesFirst`, иконки —
 * `enrichSidebarNavWithEntityTypeIcons`.
 * Режим «Все пространства» — плоский список пунктов (notes / entities / tasks / graph).
 * Типы для дерева: GET `networkle/entity_types` с `?namespace=…`, если в селекторе выбрано
 * конкретное пространство; в режиме «Все пространства» — без фильтра (типы компании).
 */

import { createMemoryBank } from '../_helpers/namespace-name.js';
import { navigationHeading } from '@platform/lib/styles/shared/records.styles.js';
import { html, css, nothing } from 'lit';
import { getDocumentationBasePath } from '@platform/lib/utils/documentation-url.js';
import './networkle-memory-allowance.js';
import './networkle-memory-connect.js';
import { PlatformServiceNavigation } from '@platform/lib/components/layout/platform-service-navigation.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import {
    selectWorkspaceName,
    setPlatformNamespaceSelection,
} from '@platform/lib/utils/platform-namespace.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import '@platform/lib/components/layout/platform-sidebar-nav-tree.js';
import '@platform/lib/components/platform-icon.js';
import { bindWorkspaceSelection, workspaceOptions } from '@platform/lib/components/layout/platform-sidebar-namespace-select.js';
import {
    buildDefaultSidebarNav,
    enrichSidebarNavWithEntityTypeIcons,
    ensureNetworkleSidebarNavAllLeavesFirst,
    mapSidebarNavFromApi,
    mergeNetworkleSidebarNavMissingGroups,
    replaceNetworkleSidebarGroupChildrenFromCanonical,
} from '../_helpers/build-default-sidebar-nav.js';
import type {
    CSSResultGroup,
    TemplateResult,
} from 'lit';
import type {
    ResourceController,
} from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

function isMemoryBank(item: Record<string, unknown>): boolean {
    return isPlainRecord(item.networkle_settings) && item.networkle_settings.agent_memory_bank === true;
}

const PRIMARY_NAV = [
    { route: 'notes', icon: 'list', label_key: 'sidebar.nav.notes' },
    { route: 'entities', icon: 'database', label_key: 'sidebar.nav.entities' },
    { route: 'graph', icon: 'share', label_key: 'sidebar.nav.graph', search: '?view=mindmap' },
];

const ORG_NAV = [
    { route: 'suggests', icon: 'sparkle', label_key: 'sidebar.nav.suggests' },
    { route: 'access_requests', icon: 'lock', label_key: 'sidebar.nav.access_requests' },
    { route: 'namespace_imports', icon: 'ai', label_key: 'sidebar.nav.ai_analysis' },
    { route: 'settings', icon: 'settings', label_key: 'sidebar.nav.settings' },
];

const SETTINGS_ALIASES = new Set(['settings', 'namespaces', 'templates', 'relationship_types']);

/**
 * @param {string} namespaceName
 * @param {Array<Record<string, unknown>>} entityTypesItems
 * @returns {string[]}
 */
function allowedTypeIdsForNamespace(namespaceName: unknown, entityTypesItems: unknown): string[] {
    if (typeof namespaceName !== 'string' || namespaceName.length === 0) {
        throw new Error('allowedTypeIdsForNamespace: namespaceName required');
    }
    const items = Array.isArray(entityTypesItems) ? entityTypesItems : [];
    const out: string[] = [];
    for (const t of items) {
        if (!isPlainRecord(t) || typeof t.type_id !== 'string' || t.type_id.length === 0) {
            continue;
        }
        if (t.namespace !== namespaceName) {
            continue;
        }
        out.push(t.type_id);
    }
    return out;
}

/**
 * @param {string} routeKey
 * @param {string} locationSearch
 * @returns {string}
 */
function networkleNavActiveTail(routeKey: unknown, locationSearch: unknown): string {
    if (typeof routeKey !== 'string' || routeKey.length === 0) {
        return '';
    }
    let q = typeof locationSearch === 'string' ? locationSearch : '';
    if (q === '?') {
        q = '';
    }
    if (q.length > 0 && !q.startsWith('?')) {
        throw new Error('networkleNavActiveTail: locationSearch must start with ?');
    }
    if (q.length === 0) {
        return routeKey;
    }
    return `${routeKey}${q}`;
}

/**
 * @param {Array<Record<string, unknown>>} nodes
 * @param {string} routeKey
 * @param {string} searchNormalized
 * @returns {string}
 */
function findNavLeafId(nodes: unknown, routeKey: string, searchNormalized: string): string {
    const list = Array.isArray(nodes) ? nodes : [];
    for (const n of list) {
        if (!isPlainRecord(n)) {
            continue;
        }
        const ch = n.children;
        if (Array.isArray(ch) && ch.length > 0) {
            const id = findNavLeafId(ch, routeKey, searchNormalized);
            if (typeof id === 'string' && id.length > 0) {
                return id;
            }
            continue;
        }
        if (typeof n.routeKey !== 'string') {
            continue;
        }
        if (n.routeKey !== routeKey) {
            continue;
        }
        const sch = typeof n.search === 'string' ? n.search : '';
        if (sch === searchNormalized) {
            return typeof n.id === 'string' ? n.id : '';
        }
    }
    return '';
}

export class NetworkleSidebar extends PlatformServiceNavigation {
    static i18nNamespace = 'networkle';

    static override styles: CSSResultGroup = [
        PlatformServiceNavigation.styles,
        css`
            platform-service-sidebar {
                --sidebar-nav-tree-children-border: none;
            }

            .memory-access { padding: var(--space-2); font-size: var(--text-sm); }
            .memory-access summary { color: var(--text-secondary); cursor: pointer; }
            .memory-access nav { display: flex; gap: var(--space-3); margin-block: var(--space-3); flex-wrap: wrap; }
            .memory-access code { user-select: all; overflow-wrap: anywhere; }
            .memory-access a { color: var(--accent); }
            platform-service-sidebar[collapsed] .memory-access { display: none; }
            .nav-section { margin-bottom: var(--space-6); }
            .nav-title { ${navigationHeading} }

            .nav-icon-wrapper {
                width: 32px;
                height: 32px;
                display: flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-md);
                border: 1px solid var(--networkle-stroke);
                background: var(--networkle-surface-muted);
                color: var(--text-secondary);
                flex-shrink: 0;
            }
            .nav-item.active .nav-icon-wrapper {
                border-color: var(--selection-stroke);
                color: var(--selection-text);
                background: var(--selection-bg);
            }

            platform-service-sidebar[collapsed] platform-sidebar-namespace-select,
            platform-service-sidebar[collapsed] .nav-title { display: none; }
        `,
    ];

    private _routeKeySel: SelectController<string | null>;
    private _onPopState: () => void;
    private _authSel: SelectController<{ company_id?: unknown } | null | undefined>;
    private readonly locale = this.select(state => state.i18n.locale);
    private readonly memoryCatalog = this.useOp('networkle/memory_catalog');
    private readonly workspace = this.select(selectWorkspaceName);
    private _namespaces: ResourceController;
    private _entityTypes: ResourceController;

    constructor() {
        super();
        this._onPopState = () => this.requestUpdate();
        this._routeKeySel = this.select((s) => s.router.routeKey);
        this._authSel = this.select((s) => s.auth.user);
        this._namespaces = this.useResource('networkle/namespaces', { autoload: true });
        this._entityTypes = this.useResource('networkle/entity_types', { autoload: false });
    }

    override connectedCallback(): void {
        super.connectedCallback();
        if (typeof window !== 'undefined') {
            this.useDomEvent(window, 'popstate', this._onPopState);
        }
        this.useEvent(CoreEvents.ROUTER_ROUTE_CHANGED, () => this.requestUpdate());
        this.useEvent(CoreEvents.UI_NAMESPACE_CHANGED, () => {
            this._reloadEntityTypesForSidebar();
            this.requestUpdate();
        });
        this.useEvent(CoreEvents.AUTH_USER_LOADED, () => this._reloadEntityTypesForSidebar());
        this.useEvent(CoreEvents.AUTH_COMPANY_SWITCHED, () => this._reloadEntityTypesForSidebar());
        bindWorkspaceSelection(this, this._namespaces, 'all');
        this._reloadEntityTypesForSidebar();
    }

    _navigate(routeKey: string, navigationOptions?: { search?: string }) {
        this.navigate(routeKey, {}, navigationOptions);
    }

    _onNavTreePick(e: CustomEvent) {
        const d = isPlainRecord(e.detail) ? e.detail : null;
        if (!d || typeof d.routeKey !== 'string' || d.routeKey.length === 0) {
            throw new Error('NetworkleSidebar: pick requires routeKey');
        }
        const rawSearch = typeof d.search === 'string' ? d.search : '';
        if (rawSearch.length > 0 && !rawSearch.startsWith('?')) {
            throw new Error('NetworkleSidebar: pick.search must start with ?');
        }
        const opts: { search?: string } = {};
        if (rawSearch.length > 0) {
            opts.search = rawSearch;
        }
        this.navigate(d.routeKey, {}, Object.keys(opts).length > 0 ? opts : undefined);
    }

    _onNamespaceChange(event: CustomEvent) {
        const user = this._authSel.value;
        if (!user || typeof user.company_id !== 'string') {
            throw new Error('NetworkleSidebar: cannot change namespace without active company_id');
        }
        if (!event.detail || typeof event.detail.value !== 'string') {
            throw new Error('NetworkleSidebar: namespace field expects change detail.value string');
        }
        const value = event.detail.value;
        setPlatformNamespaceSelection(user.company_id, value === '' ? null : value);
    }

    _reloadEntityTypesForSidebar() {
        const resolved = this.workspace.value;
        if (!resolved) {
            this._entityTypes.load(null);
            return;
        }
        this._entityTypes.load({ namespace: resolved });
    }

    _renderMemoryNamespaces(items: readonly Record<string, unknown>[]) {
        const memories = items.filter(isMemoryBank);
        const user = this._authSel.value;
        if (!user?.company_id) return '';
        const selected = this.workspace.value;
        const bank = memories.find(item => item.name === selected);
        const docs = getDocumentationBasePath({ locale: this.locale.value }) + 'memory/';
        const allowance = this.memoryCatalog.lastResult?.allowance;
        return html`
            <div class="nav-section">
                <div class="nav-title">${this.t('sidebar.agent_memory_spaces')}</div>
                <button type="button" class="nav-item"
                    @click=${() => this.openModal('networkle.namespace', createMemoryBank)}>
                    <span class="nav-icon-wrapper"><platform-icon name="plus" size="18"></platform-icon></span>
                    <span class="nav-label">${this.t('sidebar.create_memory_bank')}</span>
                </button>
                <button type="button" class="nav-item ${this._routeKeySel.value === 'memory' ? 'active' : ''}"
                    data-memory-library @click=${() => this._navigate('memory')}>
                    <span class="nav-icon-wrapper"><platform-icon name="book-open" size="18"></platform-icon></span>
                    <span class="nav-label">${this.t('routes.memory')}</span>
                </button>
                <details class="memory-access" @toggle=${(event: Event) => {
                    if (event.currentTarget instanceof HTMLDetailsElement && event.currentTarget.open) {
                        void this.memoryCatalog.run({});
                    }
                }}>
                    <summary>${this.t('sidebar.memory_access')}</summary>
                    ${bank ? html`<p>${this.t('sidebar.bank_name')} <code>${selected}</code></p>` : nothing}
                    <nav aria-label=${this.t('sidebar.memory_access')}>
                        <a href=${docs}>${this.t('sidebar.memory_guide')}</a>
                    </nav>
                    <networkle-memory-connect .bank=${bank ? selected : undefined}></networkle-memory-connect>
                    ${this.memoryCatalog.busy ? html`<platform-empty-state loading></platform-empty-state>`
                        : this.memoryCatalog.error ? html`<platform-button variant="ghost" density="compact"
                            @click=${() => this.memoryCatalog.run({})}>${this.t('sidebar.retry_catalog')}</platform-button>`
                        : allowance ? html`<networkle-memory-allowance .allowance=${allowance}></networkle-memory-allowance>` : nothing}
                </details>
                ${memories.map((ns) => {
                    const name = typeof ns.name === 'string' ? ns.name : '';
                    if (name.length === 0) {
                        throw new Error('NetworkleSidebar memory namespace name required');
                    }
                    const title = typeof ns.title === 'string' && ns.title.length > 0 ? ns.title : name;
                    return html`
                        <button
                            type="button"
                            class="nav-item ${selected === name ? 'active' : ''}"
                            @click=${() => {
                                if (!user || typeof user.company_id !== 'string') return;
                                setPlatformNamespaceSelection(user.company_id, name);
                            }}
                        >
                            <span class="nav-icon-wrapper"><platform-icon name="ai" size="18"></platform-icon></span>
                            <span class="nav-label">${title}</span>
                        </button>
                    `;
                })}
            </div>
        `;
    }

    _openCreateNamespace() {
        this.openModal('networkle.namespace', { mode: 'create' });
    }

    _openEditNamespace(name: unknown) {
        if (typeof name !== 'string' || name.length === 0) {
            throw new Error('NetworkleSidebar._openEditNamespace: name required');
        }
        this.openModal('networkle.namespace', { mode: 'edit', name });
    }

    _isActive(route: string) {
        const current = this._routeKeySel.value;
        if (route === 'settings') {
            return typeof current === 'string' && SETTINGS_ALIASES.has(current);
        }
        return current === route;
    }

    _renderNavItem(item: { search?: unknown; route: string; icon: string; label_key: string }) {
        const opts = typeof item.search === 'string' && item.search.length > 0
            ? { search: item.search }
            : undefined;
        return html`
            <button
                class="nav-item ${this._isActive(item.route) ? 'active' : ''}"
                @click=${() => this._navigate(item.route, opts)}
            >
                <span class="nav-icon-wrapper">
                    <platform-icon name=${item.icon} size="18"></platform-icon>
                </span>
                <span class="nav-label">${this.t(item.label_key)}</span>
            </button>
        `;
    }

    /**
     * @param {string} namespaceName
     * @returns {Array<Record<string, unknown>>}
     */
    _sidebarTreeNodesForNamespace(namespaceName: string): Record<string, unknown>[] {
        const items = this._namespaces.items;
        const nsRow = items.find((row: Record<string, unknown> | null) => row && row.name === namespaceName);
        const settings = nsRow && isPlainRecord(nsRow.networkle_settings) ? nsRow.networkle_settings : null;
        const navigation = settings === null ? undefined : settings.sidebar_navigation;
        const rawNav = Array.isArray(navigation) ? navigation : null;
        const fromApi = mapSidebarNavFromApi(rawNav);
        const allowed = allowedTypeIdsForNamespace(namespaceName, this._entityTypes.items);
        const labels = {
            groupNotes: this.t('sidebar.nav_group_notes'),
            groupTasks: this.t('sidebar.nav_group_tasks'),
            groupEntities: this.t('sidebar.nav_group_entities'),
            allNotes: this.t('sidebar.nav_all_notes'),
            allTasks: this.t('sidebar.nav_all_tasks'),
            allEntities: this.t('sidebar.nav_all_entities'),
            groupGraph: this.t('sidebar.nav_group_graph'),
            graphView3d: this.t('graph.view_mode_3d'),
            graphViewMindmap: this.t('graph.view_mode_mindmap'),
        };
        const entityTypesItems = this._entityTypes.items;
        const canonical = buildDefaultSidebarNav({
            allowedTypeIds: allowed,
            entityTypes: entityTypesItems,
            labels,
        });
        let base;
        if (fromApi !== null && fromApi.length > 0) {
            const patched = replaceNetworkleSidebarGroupChildrenFromCanonical(fromApi, canonical);
            base = mergeNetworkleSidebarNavMissingGroups(patched, canonical);
        } else {
            base = canonical;
        }
        return enrichSidebarNavWithEntityTypeIcons(
            ensureNetworkleSidebarNavAllLeavesFirst(base, labels),
            entityTypesItems,
        );
    }

    override render(): TemplateResult {
        const user = this._authSel.value;
        const selectValue = this.workspace.value;
        const companyId = typeof user?.company_id === 'string' ? user.company_id.trim() : '';
        const items = this._namespaces.items;

        const routeKey = this._routeKeySel.value;
        const locSearch = typeof window !== 'undefined' ? window.location.search : '';
        const searchNorm = typeof locSearch === 'string' ? locSearch : '';
        const activeTail = typeof routeKey === 'string' && routeKey.length > 0
            ? networkleNavActiveTail(routeKey, searchNorm)
            : '';

        const treeNodes = selectValue !== ''
            ? this._sidebarTreeNodesForNamespace(selectValue)
            : null;
        const activeItemId = treeNodes !== null && typeof routeKey === 'string' && routeKey.length > 0
            ? findNavLeafId(treeNodes, routeKey, searchNorm)
            : '';
        const navTreeStorageScope =
            selectValue !== '' &&
            user &&
            typeof user.company_id === 'string' &&
            user.company_id.trim().length > 0
                ? `networkle:${user.company_id.trim()}:${selectValue}`
                : '';

        return this.renderServiceSidebar(
            '/static/core/assets/service_logos/networkle_logo.svg',
            'NetWorkle',
            html`
                <div slot="header">
                    <platform-sidebar-namespace-select
                        .label=${this.t('workspace_switcher.label', null, 'platform')}
                        .value=${selectValue}
                        .companyId=${companyId}
                        .options=${workspaceOptions(items.filter(item => !isMemoryBank(item) || item.name === selectValue), companyId)}
                        .allLabel=${this.t('sidebar.all_namespaces')}
                        ?disabled=${!companyId}
                        ?loading=${this._namespaces.loading}
                        ?failed=${!!this._namespaces.error}
                        edit-title=${this.t('sidebar.edit_namespace_tooltip')}
                        add-title=${this.t('workspace_switcher.create', null, 'platform')}
                        @retry-request=${() => this._namespaces.load()}
                        @change=${this._onNamespaceChange}
                        @edit-request=${() => this._openEditNamespace(selectValue)}
                        @add-request=${this._openCreateNamespace}
                    ></platform-sidebar-namespace-select>
                </div>

                ${treeNodes === null ? html`
                    <div class="nav-section">
                        ${PRIMARY_NAV.map((item) => this._renderNavItem(item))}
                    </div>
                ` : html`
                    <div class="nav-section">
                        <platform-sidebar-nav-tree
                            .nodes=${treeNodes}
                            active-item-id=${activeItemId}
                            active-path=${activeTail}
                            storage-scope=${navTreeStorageScope}
                            ?collapsed=${this.collapsed}
                            @pick=${this._onNavTreePick}
                        ></platform-sidebar-nav-tree>
                    </div>
                `}

                ${this._renderMemoryNamespaces(items)}

                <div class="nav-section">
                    <div class="nav-title">${this.t('sidebar.org_section')}</div>
                    ${ORG_NAV.map((item) => this._renderNavItem(item))}
                </div>
            `,
        );
    }
}

customElements.define('networkle-sidebar', NetworkleSidebar);
