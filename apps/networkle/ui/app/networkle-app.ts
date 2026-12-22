/**
 * NetworkleApp — корневой компонент сервиса NETWORKLE на event-driven канон.
 *
 * Маршрутизация — через core router.effect. NETWORKLE-сервис отдаёт SPA на путях
 * `/networkle`, `/networkle/<route>`, поэтому router-effect собирается с `baseUrl: '/networkle'`.
 */

import { html } from 'lit';
import { PlatformApp } from '@platform/lib/base/PlatformApp.js';
import { createRouterEffect } from '@platform/lib/events/effects/router.effect.js';

import { memoryCatalogOp, memoryPolicyOp, memoryPublishOp, memoryWithdrawOp, memoryReadOp, memoryRecallOp } from '../events/resources/memory.resource.js';
import {
    namespacesResource,
    namespaceUpdateOp,
    namespaceEditabilityOp,
    namespaceEnsureOp,
    namespaceCreateForm,
    namespaceEditForm,
} from '../events/resources/namespaces.resource.js';
import {
    namespaceIntegrationsListOp,
    namespaceIntegrationAuthorizeOp,
    namespaceIntegrationEntitiesSyncOp,
    namespaceIntegrationAutoSyncOp,
    namespaceIntegrationAutoNoteAiOp,
    namespaceIntegrationCustomFieldsSyncOp,
} from '../events/resources/namespace-integrations.resource.js';
import {
    templatesResource,
    templateUpdateOp,
    templateSchemaOptionsOp,
    templateTypeUpsertOp,
    templateTypeDeleteOp,
} from '../events/resources/templates.resource.js';
import {
    entityTypesResource,
    entityTypeUpdateOp,
    entityTypePublicFieldsOp,
} from '../events/resources/entity-types.resource.js';
import { relationshipTypesResource } from '../events/resources/relationship-types.resource.js';
import {
    entitiesResource,
    entityCardOp,
    entityUpdateOp,
    entitiesListResource,
    entityMergeOp,
    entityBulkDeleteOp,
    entityBulkUpdateOp,
    entitySearchOp,
    entitiesLookupOp,
    entityCreateForm,
    entityEditForm,
} from '../events/resources/entities.resource.js';
import {
    notesListResource,
    noteLatestRangeOp,
    noteAnalysisDraftDiscardOp,
    noteAnalysisDraftRepairOp,
    noteAnalysisDraftSaveOp,
    noteAnalysisErrorDismissOp,
    noteAnalyzeStartOp,
    noteMarkdownFormatOp,
    noteSearchOp,
    entityCardsBulkOp,
} from '../events/resources/notes.resource.js';
import {
    dailySummaryOp,
    periodSummaryOp,
} from '../events/resources/summaries.resource.js';
import {
    relationshipsResource,
    relationshipsListResource,
} from '../events/resources/relationships.resource.js';
import { namespacesReflectOp } from '../events/resources/reflect.resource.js';
import {
    tasksResource,
    taskGetOp,
    taskCreatedEntitiesOp,
    taskKnowledgeImportStartOp,
    taskDailySummaryStartOp,
    taskPeriodSummaryStartOp,
    taskReviewCompleteOp,
    taskCancelOp,
    taskRollbackOp,
    taskRetryOp,
} from '../events/resources/tasks.resource.js';
import {
    activityTaskCreateOp,
    activityTasksListOp,
    activityTaskCreateForm,
} from '../events/resources/activity-tasks.resource.js';
import {
    suggestsListOp,
    suggestResolveOp,
    suggestDismissOp,
} from '../events/resources/suggests.resource.js';
import {
    grantsListOp,
    grantCreateOp,
    grantItemOp,
    grantRevokeOp,
} from '../events/resources/grants.resource.js';
import { accessRequestsResource, accessRequestUpdateOp } from '../events/resources/access-requests.resource.js';
import { teamSearchFacets } from '../events/resources/team-search.resource.js';
import {
    overviewGraphOp,
    influenceGraphOp,
    relatedEntitiesOp,
    entityRelationshipsOp,
    exclusiveRelatedOp,
    shortestPathOp,
    timelineBoundsOp,
    personEntitySelfOp,
} from '../events/resources/graph.resource.js';
import { laraSummaryOp } from '../events/resources/namespace-summary.resource.js';
import {
    attachmentsListOp,
    attachmentUploadOp,
    attachmentDeleteOp,
} from '../events/resources/attachments.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';

import '../components/networkle-sidebar.js';
import '../components/sheets/networkle-workspace-picker-sheet.js';
import '../pages/settings-hub-page.js';
import '../pages/daily-notes-page.js';
import '../pages/entities-page.js';
import '../pages/tasks-page.js';
import '../pages/graph-page.js';
import '../pages/suggests-page.js';
import '../pages/templates-page.js';
import '../pages/namespace-tasks-page.js';
import '../pages/relationship-types-page.js';
import '../pages/note-page.js';
import '../pages/entity-detail-page.js';
import '../pages/entity-create-page.js';
import '../pages/access-requests-page.js';
import '../pages/namespaces-page.js';
import '../pages/memory-page.js';
import '../pages/namespace-detail-page.js';
import '../pages/namespace-integrations-page.js';

import '../modals/namespace-modal.js';
import '../modals/share-modal.js';
import '../modals/access-request-modal.js';
import '../modals/ai-analysis-modal.js';
import '../modals/entity-merge-modal.js';
import '../modals/note-graph-modal.js';
import '../modals/entity-delete-modal.js';
import '../modals/knowledge-import-modal.js';
import '../modals/entity-type-create-mode-modal.js';
import '../modals/entity-type-preset-picker-modal.js';
import '../modals/activity-task-create-modal.js';

import { graphUiSlice } from '../events/resources/graph-ui.resource.js';
import { graphViewSlice } from '../events/resources/graph-view.resource.js';
import { dailyNotesUiSlice } from '../events/resources/daily-notes-ui.resource.js';
import { noteComposeSlice } from '../events/resources/note-compose.resource.js';
import { createNetworklePersistEffect } from '../events/networkle-persist.effect.js';
import { applyCompanyHostRedirectIfNeeded } from '@platform/lib/utils/company-host-guard.js';
import type { CompanyListEntry } from '@platform/lib/utils/company-host-guard.js';
import { getPlatformBus } from '@platform/lib/events/bus-singleton.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { CompanyRecord } from '@platform/lib/events/reducers/companies.js';

function companyListEntries(list: readonly CompanyRecord[]): CompanyListEntry[] {
    const entries: CompanyListEntry[] = [];
    for (const row of list) {
        const companyId = row.company_id;
        if (typeof companyId !== 'string' || companyId.length === 0) {
            throw new Error('networkle-app: company list entry company_id required');
        }
        const subdomain = row.subdomain;
        if (typeof subdomain === 'string' && subdomain.length > 0) {
            entries.push({ company_id: companyId, subdomain });
            continue;
        }
        entries.push({ company_id: companyId });
    }
    return entries;
}
import { CoreEvents } from '@platform/lib/events/contract.js';
import {
    getActivePlatformNamespaceName,
    getPlatformNamespaceSidebarSelection,
} from '@platform/lib/utils/platform-namespace.js';
import { COMPANIES_EVENTS } from '@platform/lib/events/reducers/companies.js';

import type {
    PropertyValues,
    TemplateResult,
} from 'lit';
import type {
    OpController,
} from '@platform/lib/base/use-resource.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

const NETWORKLE_ROUTES = [
    { key: 'notes',               path: '',                 titleKey: 'routes.notes' },
    { key: 'platform_services',   path: 'services',         parent: 'notes', titleKey: 'routes.platform_services' },
    { key: 'settings',            path: 'settings',         titleKey: 'routes.settings' },
    { key: 'notes',               path: 'notes',            titleKey: 'routes.notes' },
    { key: 'note',                path: 'notes/:itemId',    parent: 'notes', titleKey: 'routes.note' },
    { key: 'entities',            path: 'entities',         titleKey: 'routes.entities' },
    { key: 'entity_new',          path: 'entities/new',     parent: 'entities', titleKey: 'routes.entity_new' },
    { key: 'entity',              path: 'entities/:itemId', parent: 'entities', titleKey: 'routes.entity' },
    { key: 'tasks',               path: 'tasks',            titleKey: 'routes.tasks' },
    { key: 'task',                path: 'tasks/:workItemId', parent: 'tasks', titleKey: 'routes.task' },
    { key: 'graph',               path: 'graph',            titleKey: 'routes.graph' },
    { key: 'suggests',            path: 'suggests',         titleKey: 'routes.suggests' },
    { key: 'access_requests',     path: 'access-requests',  titleKey: 'routes.access_requests' },
    { key: 'memory',              path: 'memory',           titleKey: 'routes.memory' },
    { key: 'namespaces',              path: 'namespaces',           parent: 'settings', titleKey: 'routes.namespaces' },
    { key: 'namespace',               path: 'namespaces/:itemId',   parent: 'namespaces', titleKey: 'routes.namespace' },
    { key: 'namespace_integrations',  path: 'namespaces/:itemId/integrations', parent: 'namespace', titleKey: 'routes.namespace_integrations' },
    { key: 'templates',           path: 'templates',        parent: 'settings', titleKey: 'routes.templates' },
    { key: 'namespace_imports',   path: 'namespace_imports', parent: 'settings', titleKey: 'routes.namespace_imports' },
    { key: 'relationship_types',  path: 'relationship_types', parent: 'settings', titleKey: 'routes.relationship_types' },
];

/**
 * Нижняя навигация (mobile shell 2026): 4 первичных вкладки сервиса + профиль (service-switcher).
 * Видна только на ≤767px. На fullscreen-маршрутах (нет таких в NETWORKLE сегодня) скрывается через bottomNavHideOnRoutes.
 */
const NETWORKLE_BOTTOM_NAV_ITEMS = [
    { key: 'notes',    routeKey: 'notes',    icon: 'note',         labelKey: 'bottom_nav.notes' },
    { key: 'tasks',    routeKey: 'tasks',    icon: 'checklist',    labelKey: 'bottom_nav.tasks' },
    { key: 'graph',    routeKey: 'graph',    icon: 'share',        labelKey: 'bottom_nav.graph' },
    { key: 'spaces', sheet: 'networkle.workspace_picker', icon: 'layers', labelKey: 'bottom_nav.spaces' },
    { key: 'profile',  sheet: 'platform.service_switcher', icon: 'user', labelKey: 'bottom_nav.profile' },
];

export class NetworkleApp extends PlatformApp {
    static defaultI18nNamespace = 'networkle';
    static bottomNavItems = NETWORKLE_BOTTOM_NAV_ITEMS;
    static bottomNavHideOnRoutes = [];
    static platformAssistant = {
        serviceId: 'networkle',
        branchId: 'networkle',
        showLauncher: true,
    };

    private _companiesListSel: SelectController<CompanyRecord[]>;
    private _companiesLoadingSel: SelectController<boolean>;
    private _laraActiveCompanySel: SelectController<string | null>;
    private _laraSummary: OpController;

    constructor() {
        super();
        this._companiesListSel = this.select((s) => s.companies.list);
        this._companiesLoadingSel = this.select((s) => s.companies.loading);
        this._laraActiveCompanySel = this.select((s) => s.auth.activeCompanyId);
        this._laraSummary = this.useOp('networkle/lara_summary');
    }

    static factories = [
        memoryCatalogOp,
        memoryPolicyOp,
        memoryPublishOp,
        memoryWithdrawOp,
        memoryReadOp,
        memoryRecallOp,
        namespacesResource,
        namespaceUpdateOp,
        namespaceEnsureOp,
        namespaceEditabilityOp,
        namespaceCreateForm,
        namespaceEditForm,
        namespaceIntegrationsListOp,
        namespaceIntegrationAuthorizeOp,
        namespaceIntegrationEntitiesSyncOp,
        namespaceIntegrationAutoSyncOp,
        namespaceIntegrationAutoNoteAiOp,
        namespaceIntegrationCustomFieldsSyncOp,
        templatesResource,
        templateUpdateOp,
        templateSchemaOptionsOp,
        templateTypeUpsertOp,
        templateTypeDeleteOp,
        entityTypesResource,
        entityTypeUpdateOp,
        entityTypePublicFieldsOp,
        relationshipTypesResource,
        entitiesResource,
        entityCardOp,
        entityUpdateOp,
        entitiesListResource,
        entityMergeOp,
        entityBulkDeleteOp,
        entityBulkUpdateOp,
        entitySearchOp,
        entitiesLookupOp,
        entityCreateForm,
        entityEditForm,
        notesListResource,
        noteLatestRangeOp,
        noteAnalysisDraftSaveOp,
        noteAnalysisDraftDiscardOp,
        noteAnalysisErrorDismissOp,
        noteAnalysisDraftRepairOp,
        noteAnalyzeStartOp,
        noteMarkdownFormatOp,
        noteSearchOp,
        entityCardsBulkOp,
        dailySummaryOp,
        periodSummaryOp,
        relationshipsResource,
        relationshipsListResource,
        tasksResource,
        activityTaskCreateOp,
        activityTasksListOp,
        activityTaskCreateForm,
        taskGetOp,
        taskCreatedEntitiesOp,
        taskKnowledgeImportStartOp,
        taskDailySummaryStartOp,
        taskPeriodSummaryStartOp,
        taskReviewCompleteOp,
        taskCancelOp,
        taskRollbackOp,
        taskRetryOp,
        suggestsListOp,
        suggestResolveOp,
        suggestDismissOp,
        grantsListOp,
        grantCreateOp,
        grantItemOp,
        grantRevokeOp,
        accessRequestsResource,
        accessRequestUpdateOp,
        teamSearchFacets,
        overviewGraphOp,
        influenceGraphOp,
        relatedEntitiesOp,
        entityRelationshipsOp,
        exclusiveRelatedOp,
        shortestPathOp,
        timelineBoundsOp,
        personEntitySelfOp,
        namespacesReflectOp,
        laraSummaryOp,
        attachmentsListOp,
        attachmentUploadOp,
        attachmentDeleteOp,
        platformFileCreateOp,
        graphUiSlice,
        graphViewSlice,
        dailyNotesUiSlice,
        noteComposeSlice,
    ];

    override getBaseUrl() { return '/networkle'; }

    override getRoutes() { return []; }

    override getServiceEffects() {
        return [
            createRouterEffect({ baseUrl: '/networkle', routes: NETWORKLE_ROUTES }),
            createNetworklePersistEffect(),
        ];
    }

    override updated(changed: PropertyValues<this>): void {
        super.updated(changed);
        const auth = this._authSelect.value;
        applyCompanyHostRedirectIfNeeded(
            auth,
            companyListEntries(this._companiesListSel.value),
            this._companiesLoadingSel.value,
            { loadCompanies: () => this.dispatch(COMPANIES_EVENTS.LOAD_REQUESTED, null) },
        );
        this._hydrateNetworkleNamespaceSelection(auth);
    }

    /**
     * Сайдбар читает выбор из localStorage сразу; state.ui.namespace заполняется здесь.
     * Страницы с **`NetworkleNamespacePage`** берут фильтр через **`selectNetworkleApiNamespace`** (тот же
     * тот же источник), чтобы первый запрос после F5 совпадал с сайдбаром.
     */
    _hydrateNetworkleNamespaceSelection(auth: { status: string; user: { company_id?: unknown } | null } | null | undefined) {
        if (!auth || auth.status !== 'authenticated' || !auth.user) {
            return;
        }
        const cid: unknown = auth.user.company_id;
        if (typeof cid !== 'string' || cid.trim().length === 0) {
            return;
        }
        const trimmed = cid.trim();
        const bus = getPlatformBus();
        const map = bus.getState().ui.namespace.selectionByCompany;
        if (map != null && typeof map === 'object' && Object.prototype.hasOwnProperty.call(map, trimmed)) {
            return;
        }
        const selection = getPlatformNamespaceSidebarSelection(trimmed);
        this.dispatch(
            CoreEvents.UI_NAMESPACE_CHANGED,
            { company_id: trimmed, selection },
            { source: 'local' },
        );
    }

    override async getPlatformAssistantContextVariables(routeKey: string, params: Record<string, string>): Promise<Record<string, unknown>> {
        const companyId = this._laraActiveCompanySel.value;
        if (typeof companyId !== 'string' || companyId.trim() === '') {
            throw new Error('NETWORKLE Lara context requires active company_id');
        }
        const namespace = getActivePlatformNamespaceName(companyId.trim());
        const summary = await this._laraSummary.run({ namespace });
        if (!isPlainRecord(summary)) {
            throw new Error('NETWORKLE Lara summary request failed');
        }
        const context = {
            namespace,
            networkle_knowledge_imports_awaiting_review: summary.knowledge_imports_awaiting_review,
            networkle_knowledge_imports_in_progress: summary.knowledge_imports_in_progress,
            networkle_notes_analysis_draft_not_applied: summary.notes_with_analysis_draft_not_applied,
            networkle_lara_summary_json: JSON.stringify(summary),
        };
        if (routeKey === 'note' && typeof params.itemId === 'string' && params.itemId !== '') {
            return { ...context, note_id: params.itemId };
        }
        if (routeKey === 'entity' && typeof params.itemId === 'string' && params.itemId !== '') {
            return { ...context, entity_id: params.itemId };
        }
        if (
            (routeKey === 'namespace' || routeKey === 'namespace_integrations')
            && typeof params.itemId === 'string'
            && params.itemId !== ''
        ) {
            return { ...context, namespace_id: params.itemId };
        }
        return context;
    }

    override renderRoute(routeKey: string | null, params: Record<string, string>): TemplateResult {
        let content;
        switch (routeKey) {
            case 'platform_services':
                content = html`<platform-services-page></platform-services-page>`;
                break;
            case 'settings':            content = html`<networkle-settings-hub-page></networkle-settings-hub-page>`; break;
            case 'notes':               content = html`<networkle-daily-notes-page></networkle-daily-notes-page>`; break;
            case 'note':                content = html`<networkle-note-page .noteId=${params.itemId}></networkle-note-page>`; break;
            case 'entities':            content = html`<networkle-entities-page></networkle-entities-page>`; break;
            case 'entity_new':         content = html`<networkle-entity-create-page></networkle-entity-create-page>`; break;
            case 'entity':              content = html`<networkle-entity-detail-page .itemId=${params.itemId}></networkle-entity-detail-page>`; break;
            case 'tasks':               content = html`<networkle-tasks-page></networkle-tasks-page>`; break;
            case 'task':                content = html`<networkle-tasks-page></networkle-tasks-page>`; break;
            case 'graph':               content = html`<networkle-graph-page></networkle-graph-page>`; break;
            case 'suggests':            content = html`<networkle-suggests-page></networkle-suggests-page>`; break;
            case 'access_requests':     content = html`<networkle-access-requests-page></networkle-access-requests-page>`; break;
            case 'memory':              content = html`<networkle-memory-page></networkle-memory-page>`; break;
            case 'namespaces':              content = html`<networkle-namespaces-page></networkle-namespaces-page>`; break;
            case 'namespace':               content = html`<networkle-namespace-detail-page .itemId=${params.itemId}></networkle-namespace-detail-page>`; break;
            case 'namespace_integrations':  content = html`<networkle-namespace-integrations-page .itemId=${params.itemId}></networkle-namespace-integrations-page>`; break;
            case 'templates':           content = html`<networkle-templates-page></networkle-templates-page>`; break;
            case 'namespace_imports':   content = html`<networkle-namespace-tasks-page></networkle-namespace-tasks-page>`; break;
            case 'relationship_types':  content = html`<networkle-relationship-types-page></networkle-relationship-types-page>`; break;
            default:                    content = html`<networkle-daily-notes-page></networkle-daily-notes-page>`; break;
        }
        const graphIslandFullBleed = routeKey === 'graph';
        const mobileFullBleed = routeKey === 'notes' || routeKey === 'note' || routeKey === 'entities' || routeKey === 'entity';
        const islandPadding = graphIslandFullBleed ? 'none' : mobileFullBleed ? 'desktop' : 'md';
        const islandContentNoScroll = graphIslandFullBleed || routeKey === 'entities' || routeKey === 'entity' || routeKey === 'tasks' || routeKey === 'task';
        return this.renderIsland(content, {
            sidebar: html`<networkle-sidebar></networkle-sidebar>`,
            padding: islandPadding,
            safeBottom: true,
            contentNoScroll: islandContentNoScroll,
        });
    }
}

customElements.define('networkle-app', NetworkleApp);
