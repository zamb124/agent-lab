import { catalogStatus, visibleFlows } from '../_helpers/flow-catalog.js';
import { mobileChatFor, mobileResumeHash, forgetMobileChat } from '@platform/lib/utils/mobile-chat.js';
import { chatSessionRoute } from '../_helpers/chat-route.js';
import { mobileShell } from '@platform/lib/utils/mobile-shell.js';
import { routeModule } from '@platform/lib/utils/route-module.js';
const homePage = routeModule(() => import('../pages/flows-home-page.js'));
const chatPage = routeModule(() => import('../pages/chat-page.js'));
const skillsPage = routeModule(() => import('../pages/flows-agent-skills-page.js'));
const editorPage = routeModule(() => import('../pages/flow-editor-page.js'));
const evaluationPage = routeModule(() => import('../pages/flows-evaluation-page.js'));
/**
 * FlowsApp — корневой Lit-компонент сервиса flows.
 *
 * Все доменные операции описаны фабриками в `apps/flows/ui/events/resources/*`.
 * Runtime UI — единый `<platform-flow-ui>` (core/lib/flow-ui): document/tasks/
 * artifacts, A2A SSE и voice внутри компонента, не в фабриках. Задачи
 * (включая HITL) ведутся в сервисе worktracker, а не во flows UI.
 *
 * Маршруты заданы декларативно через `createRouterEffect` (см. SYNC_ROUTES
 * для образца). `renderRoute` — switch по routeKey.
 */

import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { CompanyRecord } from '@platform/lib/events/reducers/companies.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css } from 'lit';
import { PlatformApp, renderPlatformAppShell } from '@platform/lib/base/PlatformApp.js';
import { createRouterEffect } from '@platform/lib/events/effects/router.effect.js';

import { flowsResource, flowUpdateOp, flowReloadFromBundleOp, flowVersionsListOp, flowContractSchemaOp,
         flowCreateAssistantOp, flowStoreBundlesOp, flowValidateOp, branchCreateOp, branchUpdateOp,
         branchRemoveOp, flowVoiceSessionQueryOp, flowPreviewShareOp } from '../events/resources/flows.resource.js';
import { flowUiSchemaOp, flowUiTemplatesOp } from '../events/resources/flow-ui.resource.js';
import { toolsResource, toolsAllOp } from '../events/resources/tools.resource.js';
import { toolTagGroupsOp } from '../events/resources/tool-tag-groups.resource.js';
import { workQueuesResource } from '@platform/lib/events/resources/work-queues.resource.js';
import { flowsVoiceProvidersCatalogLoadOp } from '@platform/lib/events/resources/voice-providers-catalog.resource.js';
import {
    agentSkillsResource,
    agentSkillImportOp,
    agentSkillsEnsureSeedOp,
} from '../events/resources/agent-skills.resource.js';
import { resourcesBundleResource } from '../events/resources/resources-bundle.resource.js';
import { namespaceEnsureOp, namespacesResource as networkleNamespacesResource } from '../../../networkle/ui/events/resources/namespaces.resource.js';
import { memoryCatalogOp, memoryPolicyOp, memoryPublishOp, memoryWithdrawOp, memoryReadOp, memoryRecallOp } from '../../../networkle/ui/events/resources/memory.resource.js';
import {
    entitiesResource as networkleEntitiesResource,
    entitySearchOp,
    entityAggregateOp,
    entityUpdateOp,
} from '../../../networkle/ui/events/resources/entities.resource.js';
import { overviewGraphOp, influenceGraphOp } from '../../../networkle/ui/events/resources/graph.resource.js';
import { entityTypesResource as networkleEntityTypesResource } from '../../../networkle/ui/events/resources/entity-types.resource.js';
import { relationshipTypesResource as networkleRelationshipTypesResource } from '../../../networkle/ui/events/resources/relationship-types.resource.js';
import { mcpServersResource, mcpServersListOp, mcpServerSyncOp, mcpServerTestOp, mcpServerResetCatalogDefaultsOp, mcpBrandingLoadOp, mcpBrandingSlugSuggestOp, mcpBrandingUpsertOp, mcpBrandingRemoveOp, mcpCatalogStoreLoadOp, mcpCatalogInstallOp, mcpCatalogUninstallOp } from '../events/resources/mcp.resource.js';
import {
    datasourcesResource,
    datasourceTestOp,
    datasourceIntrospectOp,
    datasourceQueryOp,
    datasourceExecuteOp,
} from '../events/resources/datasources.resource.js';
import { triggersListOp, triggerGetOp, triggerCreateOp, triggerUpdateOp,
         triggerRemoveOp, triggerVerifyOp, triggerReregisterOp, triggerTestOp,
         platformEventsCatalogOp } from '../events/resources/triggers.resource.js';
import { secretsVariablesResource } from '@platform/lib/events/resources/secrets-variables.resource.js';
import { secretsVariablesResolveOp } from '@platform/lib/events/resources/secrets-variables-resolve.resource.js';
import { secretsVariableVersionsLoadOp } from '@platform/lib/events/resources/secrets-variable-versions.resource.js';
import { nodesCatalogResource } from '../events/resources/nodes-catalog.resource.js';
import { sessionsResource, sessionStateOp } from '../events/resources/sessions.resource.js';
import { tracesBySessionOp, tracesByTaskOp, tracesByTraceOp, tracesByHandoffChainOp } from '../events/resources/traces.resource.js';
import {
    durableHistoryOp,
    durableBranchesOp,
    durableStateAtOp,
    durableForkOp,
    durableRewindOp,
    durableRetryFromFailureOp,
    durableManualPatchOp,
} from '../events/resources/durable-history.resource.js';
import {
    logsByTraceOp,
    logsBySessionOp,
    logsByRequestOp,
    logsBySpanOp,
    logsByUserOp,
} from '../events/resources/logs.resource.js';
import {
    nodeTypesOp,
    resourceTypesOp,
    exceptionAbsorbAllowNamesOp,
    executionLimitsOp,
} from '../events/resources/metadata.resource.js';
import { modelsListOp } from '../events/resources/models.resource.js';
import { providersListOp } from '../events/resources/providers.resource.js';
import { codeLspSessionOp, codeDocumentationOp, codeTemplatesOp,
         codeAllowanceOp, codeEditorStateOp, codeSourceOp, codeFlowFunctionsOp,
         codeToolSourceOp, codeAnalyzeOp, codeParseSignatureOp, codeValidateOp,
         codeDebugOp, codeExecuteOp } from '../events/resources/code.resource.js';
import { promptRenderOp } from '../events/resources/prompts.resource.js';
import { dataflowInspectOp } from '../events/resources/dataflow.resource.js';
import { contextEstimateOp } from '@platform/lib/events/resources/flows-context-estimate.resource.js';
import { llmContextResolveParentOp } from '@platform/lib/events/resources/flows-llm-context.resource.js';
import { namespacesResource } from '@platform/lib/events/resources/rag-namespaces.resource.js';
import {
    documentsResource,
    documentUploadOp,
    documentRemoveOp,
} from '@platform/lib/events/resources/rag-documents.resource.js';
import { documentStatusResource } from '@platform/lib/events/resources/rag-document-status.resource.js';
import { searchOp, searchDefaultsOp } from '@platform/lib/events/resources/rag-search.resource.js';
import { flowsRagNodeTestSlice } from '../events/resources/rag-node-test.resource.js';
import { registerNodeTestRunHandler } from '../_helpers/node-test-run-registry.js';
import { codeExecuteTestRunHandler } from '../_helpers/node-test-run-code-execute.js';
import { ragSearchTestRunHandler } from '../_helpers/node-test-run-rag-search.js';
import {
    flowsDataTableCreateOp,
    flowsDataTableSnapshotOp,
} from '../events/resources/data-tables.resource.js';
import {
    flowsCodeAgentEnsureSourceOp,
    flowsCodeAgentImportGitOp,
    flowsCodeAgentImportArchiveOp,
    flowsCodeAgentCopyTreeOp,
    flowsCodeAgentRebuildOp,
    flowsCodeAgentStatusOp,
    flowsCodeAgentLogsOp,

} from '../events/resources/code-agent.resource.js';
import { catalogItemsOp } from '@platform/lib/events/resources/office-catalog-items.resource.js';
import {
    integrationsListOp,
    integrationsRemoveOp,
    googleWorkspaceAuthorizeOp,
    googleWorkspaceCompanyGetOp,
    googleWorkspaceCompanyPutOp,
    googleWorkspaceCompanyDeleteOp,
} from '../events/resources/integrations.resource.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { apiConsoleRunOp } from '../events/resources/api-console.resource.js';
import { editorResource, stickyNoteUpsertOp } from '../events/resources/editor.resource.js';
import { executionUiSlice } from '../events/resources/execution-ui.resource.js';
import { interfaceEditorSlice } from '../events/resources/interface-editor.resource.js';
import {
    evaluationUiSlice,
    evaluationEvaluatorCatalogOp,
    evaluationSuitesListOp,
    evaluationSuiteCreateOp,
    evaluationSuiteUpdateOp,
    evaluationSuiteArchiveOp,
    evaluationCasesListOp,
    evaluationCaseCreateOp,
    evaluationCaseUpdateOp,
    evaluationCaseDeleteOp,
    evaluationCaseImportOp,
    evaluationCaseFromDialogOp,
    evaluationCaseFromTraceOp,
    evaluationRunsListOp,
    evaluationRunCreateOp,
    evaluationRunGetOp,
    evaluationRunCancelOp,
    evaluationRunCasesOp,
    evaluationRunEventsOp,
    evaluationRunEventsPageOp,
    evaluationMatrixGetOp,
    evaluationCompareRunsOp,
    evaluationCaseRunTraceOp,
    evaluationAnnotationsListOp,
    evaluationAnnotationCreateOp,
    evaluationBaselinesListOp,
    evaluationBaselineSetOp,
    evaluationGatePoliciesListOp,
    evaluationMonitorsListOp,
    evaluationMonitorObservationsOp,
    evaluationMonitorObservationCaseCreateOp,
    evaluationPairwiseJudgmentCreateOp,
    evaluationRubricsListOp,
    evaluationRubricCreateOp,
    evaluationRubricVersionsListOp,
    evaluationRubricVersionCreateOp,
} from '../events/resources/evaluation.resource.js';
import type { FlowEditorPage } from '../pages/flow-editor-page.js';
import type { ClientToolsHandler } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';
import { createFlowsEditorClientTools } from '../components/editor/flows-editor-client-tools.js';
import { createInterfaceClientTools } from '../components/interface-editor/interface-editor-client-tools.js';
import { interfaceDocumentKey, interfaceDraftDirty, resolvedInterfaceConfig } from '../components/interface-editor/interface-editor-drafts.js';
import { asString, executionBranchId } from '../_helpers/flows-resolvers.js';
import {
    LARA_FLOWS_BRANCH_ID,
    type LaraFlowsOptions,
    buildLaraFlowsContext,
    flattenLaraFlowsContext,
} from '../_helpers/lara-node-helper.js';
import { applyCompanyHostRedirectIfNeeded, companyListEntries } from '@platform/lib/utils/company-host-guard.js';
import { COMPANIES_EVENTS } from '@platform/lib/events/reducers/companies.js';
import '../components/flows-catalog-list.js';
import '../components/flows-sidebar.js';
import type {CSSResultGroup, PropertyValues, TemplateResult} from 'lit';
import '@platform/lib/components/platform-empty-state.js';

registerNodeTestRunHandler(codeExecuteTestRunHandler);
registerNodeTestRunHandler(ragSearchTestRunHandler);

const FLOWS_ROUTES = [
    { key: 'list',                 path: '',                              titleKey: 'routes.list' },
    { key: 'agent_picker',         path: 'catalog/agents',                titleKey: 'routes.agent_picker' },
    { key: 'platform_services',    path: 'services', parent: 'list',      titleKey: 'routes.platform_services' },
    { key: 'agent_skills',         path: 'skills', parent: 'list',        titleKey: 'routes.agent_skills' },
    { key: 'flow_canvas',          path: 'drafts/:draftId/editor',      parent: 'list', titleKey: 'flow_create_modal.blank' },
    { key: 'flow_chat',            path: ':flowId',                       parent: 'list', titleKey: 'routes.flow_chat' },
    // Chat branch/session parent is list (not flow_chat): crumbs are Overview / <flow> [/ <branch>],
    // not Overview / Flow / Flow. Entity names come from chat-page current-label + trail.
    { key: 'flow_chat_branch',     path: ':flowId/branch/:branchId',      parent: 'list', titleKey: 'routes.flow_chat_branch' },
    { key: 'flow_chat_session',    path: ':flowId/session/:sessionId',    parent: 'list', titleKey: 'routes.flow_chat_session' },
    // A session belongs to the branch it was created with, so the branch stays in the
    // URL: reload and "New screen" must not fall back to the base flow.
    { key: 'flow_chat_branch_session', path: ':flowId/branch/:branchId/session/:sessionId', parent: 'list', titleKey: 'routes.flow_chat_branch_session' },
    { key: 'flow_editor',          path: ':flowId/editor',                parent: 'flow_chat', titleKey: 'routes.flow_editor' },
    { key: 'flow_editor_branch',   path: ':flowId/editor/:branchId',      parent: 'flow_editor', titleKey: 'routes.flow_editor_branch' },
    { key: 'flow_evaluation',      path: ':flowId/evaluation',            parent: 'flow_chat', titleKey: 'routes.flow_evaluation' },
    { key: 'flow_evaluation_branch', path: ':flowId/evaluation/:branchId', parent: 'flow_evaluation', titleKey: 'routes.flow_evaluation_branch' },
];

/**
 * Нижняя навигация (mobile shell 2026): агенты, обзор, профиль.
 * На маршруте чата или редактора капсула скрыта; из чата возврат — кнопка в шапке.
 */
const FLOWS_BOTTOM_NAV_ITEMS = [
    { key: 'agents',   routeKey: 'agent_picker', icon: 'chat', labelKey: 'bottom_nav.agents' },
    { key: 'flows',    routeKey: 'list',     icon: 'workflow',  labelKey: 'bottom_nav.flows' },
    { key: 'profile',  sheet: 'platform.service_switcher', icon: 'user', labelKey: 'bottom_nav.profile' },
];

const FLOW_CHAT_ROUTES = [
    'flow_chat',
    'flow_chat_branch',
    'flow_chat_session',
    'flow_chat_branch_session',
];

const FLOW_EDITOR_ROUTES = ['flow_canvas', 'flow_editor', 'flow_editor_branch'];

const FLOW_HEADER_ASSISTANT_ROUTES = [...FLOW_EDITOR_ROUTES, 'flow_evaluation', 'flow_evaluation_branch'];

const FLOWS_BOTTOM_NAV_HIDE_ON_ROUTES = [
    ...FLOW_CHAT_ROUTES,
    ...FLOW_HEADER_ASSISTANT_ROUTES,
];

export class FlowsApp extends PlatformApp {
    static defaultI18nNamespace = 'flows';
    static bottomNavItems = FLOWS_BOTTOM_NAV_ITEMS;
    static bottomNavHideOnRoutes = FLOWS_BOTTOM_NAV_HIDE_ON_ROUTES;
    static platformAssistant = {
        serviceId: 'flows',
        branchId: LARA_FLOWS_BRANCH_ID,
        showLauncher: true,
    };

    static factories = [
        flowsResource,
        flowUpdateOp,
        flowReloadFromBundleOp,
        flowVersionsListOp,
        flowCreateAssistantOp, flowStoreBundlesOp,
        flowContractSchemaOp,
        flowValidateOp,
        branchCreateOp,
        branchUpdateOp,
        branchRemoveOp,
        flowsVoiceProvidersCatalogLoadOp,
        flowVoiceSessionQueryOp,
        flowPreviewShareOp,
        flowUiSchemaOp,
        flowUiTemplatesOp,
        toolsResource,
        toolsAllOp,
        namespaceEnsureOp,
        memoryCatalogOp,
        memoryPolicyOp,
        memoryPublishOp,
        memoryWithdrawOp,
        memoryReadOp,
        memoryRecallOp,
        networkleNamespacesResource,
        networkleEntitiesResource,
        entitySearchOp,
        entityAggregateOp,
        entityUpdateOp,
        overviewGraphOp,
        influenceGraphOp,
        networkleEntityTypesResource,
        networkleRelationshipTypesResource,
        toolTagGroupsOp,
        workQueuesResource,
        agentSkillsResource,
        agentSkillImportOp,
        agentSkillsEnsureSeedOp,
        resourcesBundleResource,
        mcpServersResource,
        mcpServersListOp,
        mcpServerSyncOp,
        mcpServerTestOp,
        mcpServerResetCatalogDefaultsOp,
        mcpBrandingLoadOp,
        mcpBrandingSlugSuggestOp,
        mcpBrandingUpsertOp,
        mcpBrandingRemoveOp,
        mcpCatalogStoreLoadOp,
        mcpCatalogInstallOp,
        mcpCatalogUninstallOp,
        datasourcesResource,
        datasourceTestOp,
        datasourceIntrospectOp,
        datasourceQueryOp,
        datasourceExecuteOp,
        triggersListOp,
        triggerGetOp,
        triggerCreateOp,
        triggerUpdateOp,
        triggerRemoveOp,
        triggerVerifyOp,
        triggerReregisterOp,
        triggerTestOp,
        platformEventsCatalogOp,
        secretsVariablesResource,
        secretsVariablesResolveOp,
        secretsVariableVersionsLoadOp,
        nodesCatalogResource,
        sessionsResource,
        sessionStateOp,
        tracesBySessionOp,
        tracesByTaskOp,
        tracesByTraceOp,
        tracesByHandoffChainOp,
        durableHistoryOp,
        durableBranchesOp,
        durableStateAtOp,
        durableForkOp,
        durableRewindOp,
        durableRetryFromFailureOp,
        durableManualPatchOp,
        logsByTraceOp,
        logsBySessionOp,
        logsByRequestOp,
        logsBySpanOp,
        logsByUserOp,
        nodeTypesOp,
        resourceTypesOp,
        exceptionAbsorbAllowNamesOp,
        executionLimitsOp,
        modelsListOp,
        providersListOp,
        codeLspSessionOp,
        codeDocumentationOp,
        codeTemplatesOp,
        codeAllowanceOp,
        codeEditorStateOp,
        codeSourceOp,
        codeFlowFunctionsOp,
        codeToolSourceOp,
        codeAnalyzeOp,
        codeParseSignatureOp,
        codeValidateOp,
        codeDebugOp,
        codeExecuteOp,
        dataflowInspectOp,
        contextEstimateOp,
        llmContextResolveParentOp,
        namespacesResource,
        searchDefaultsOp,
        documentsResource,
        documentUploadOp,
        documentStatusResource,
        documentRemoveOp,
        searchOp,
        flowsRagNodeTestSlice,
        flowsDataTableCreateOp,
        flowsDataTableSnapshotOp,
        flowsCodeAgentEnsureSourceOp,
        flowsCodeAgentImportGitOp,
        flowsCodeAgentImportArchiveOp,
        flowsCodeAgentCopyTreeOp,
        flowsCodeAgentRebuildOp,
        flowsCodeAgentStatusOp,
        flowsCodeAgentLogsOp,

        catalogItemsOp,
        promptRenderOp,
        integrationsListOp,
        integrationsRemoveOp,
        googleWorkspaceAuthorizeOp,
        googleWorkspaceCompanyGetOp,
        googleWorkspaceCompanyPutOp,
        googleWorkspaceCompanyDeleteOp,
        platformFileCreateOp,
        apiConsoleRunOp,
        editorResource,

        stickyNoteUpsertOp,
        executionUiSlice,
        interfaceEditorSlice,
        evaluationUiSlice,
        evaluationEvaluatorCatalogOp,
        evaluationSuitesListOp,
        evaluationSuiteCreateOp,
        evaluationSuiteUpdateOp,
        evaluationSuiteArchiveOp,
        evaluationCasesListOp,
        evaluationCaseCreateOp,
        evaluationCaseUpdateOp,
        evaluationCaseDeleteOp,
        evaluationCaseImportOp,
        evaluationCaseFromDialogOp,
        evaluationCaseFromTraceOp,
        evaluationRunsListOp,
        evaluationRunCreateOp,
        evaluationRunGetOp,
        evaluationRunCancelOp,
        evaluationRunCasesOp,
        evaluationRunEventsOp,
        evaluationRunEventsPageOp,
        evaluationMatrixGetOp,
        evaluationCompareRunsOp,
        evaluationCaseRunTraceOp,
        evaluationAnnotationsListOp,
        evaluationAnnotationCreateOp,
        evaluationBaselinesListOp,
        evaluationBaselineSetOp,
        evaluationGatePoliciesListOp,
        evaluationMonitorsListOp,
        evaluationMonitorObservationsOp,
        evaluationMonitorObservationCaseCreateOp,
        evaluationPairwiseJudgmentCreateOp,
        evaluationRubricsListOp,
        evaluationRubricCreateOp,
        evaluationRubricVersionsListOp,
        evaluationRubricVersionCreateOp,
    ];

    static override styles: CSSResultGroup = [
        PlatformApp.styles,
        css`
            flow-editor-page,
            flows-evaluation-page {
                flex: 1;
                min-width: 0;
                min-height: 0;
                height: 100%;
            }
            flows-home-page,
            flows-agent-skills-page {
                min-width: 0;
            }
            flows-agent-skills-page {
                flex: 1;
                min-height: 0;
                height: 100%;
            }
        `,
    ];
    private readonly _editor: ControllerFor<'flows/editor'> = this.useOp('flows/editor');
    private readonly _interfaceUi = this.useSlice('flows/interface_editor');
    private readonly _interfaceSchema = this.useOp('flows/flow_ui_schema');
    protected override readonly platformAssistantClientTools = this._assistantTools();

    private _assistantTools(): ClientToolsHandler {
        const t = (key: string) => this.t(key, null, 'flows');
        const pages = createInterfaceClientTools(this._interfaceUi, () => this._interfaceScope(), t);
        const graph = createFlowsEditorClientTools(this._editor, () =>
            this._editor.state.workspace === 'logic' ? this._editorScope() : null, t, () => {
                const panel = this.assistantDrawer?.panelBounds;
                const canvas = this.renderRoot.querySelector<FlowEditorPage>('flow-editor-page')?.canvasBounds;
                if (!panel || !canvas || panel.top >= canvas.bottom || panel.bottom <= canvas.top) return;
                const left = Math.max(0, panel.left - canvas.left);
                const right = Math.max(0, canvas.right - panel.right);
                const space = Math.max(left, right);
                if (space >= canvas.width) return;
                if (space < 320) {
                    this.collapseAssistant();
                    return;
                }
                return { width: canvas.width, height: canvas.height, space, offset: left >= right ? 0 : canvas.width - right };
            });
        const active = () => this._editor.state.workspace === 'interface' ? pages : graph;
        return {
            deviceName: null,
            get clientToolNames() { return active().clientToolNames ?? []; },
            execute: (...args) => active().execute(...args),
        };
    }
    private _flows: ControllerFor<'flows/flows'>;
    private _companiesListSel: SelectController<readonly CompanyRecord[]>;
    private _companiesLoadingSel: SelectController<boolean>;
    private _flowsMobile: boolean;
    protected launchAgent: string | null = mobileShell && !location.search && (!location.hash || location.hash === mobileResumeHash) ? 'lara' : null;

    constructor() {
        super();
        this._flows = this.useResource('flows/flows');
        this._companiesListSel = this.select((s) => s.companies.list);
        this._companiesLoadingSel = this.select((s) => s.companies.loading);
        this._flowsMobile = window.matchMedia('(max-width: 767px)').matches;
    }

    override async connectedCallback(): Promise<void> {
        super.connectedCallback();
        const media = window.matchMedia('(max-width: 767px)');
        const sync = () => {
            if (this._flowsMobile === media.matches) return;
            this._flowsMobile = media.matches;
            this.requestUpdate();
        };
        this.useDomEvent(media, 'change', sync);
        sync();
    }

    protected override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (!this._bootstrapped) {
            return;
        }
        const auth = this._authSelect.value;
        // The authenticated shell owns the catalog, including direct mobile routes.
        if (auth.status === 'authenticated' && auth.activeCompanyId && this._flows.state.lastListQuery === null) {
            this._flows.load();
        }
        const host = applyCompanyHostRedirectIfNeeded(
            auth,
            companyListEntries(this._companiesListSel.value),
            this._companiesLoadingSel.value,
            { loadCompanies: () => this.dispatch(COMPANIES_EVENTS.LOAD_REQUESTED, null) },
        );
        if (mobileShell && host !== 'ok') return;
        // Only the first route can consume the launch intent.
        const route = this._routerSelect.value.routeKey;
        if (route && route !== 'list') this.launchAgent = null;
        if (mobileShell && route && !this.launchAgent && location.hash !== mobileResumeHash && !FLOW_CHAT_ROUTES.includes(route)
            && mobileChatFor(auth.user?.user_id, auth.activeCompanyId)) forgetMobileChat();
        if (route === 'list' && auth.status === 'authenticated' && this.launchAgent) {
            // As with an explicit session link, the interface and history authorize this
            // specific conversation. A catalog refresh can finish later or be offline.
            const chat = mobileShell && location.hash === mobileResumeHash
                ? mobileChatFor(auth.user?.user_id, auth.activeCompanyId) : null;
            if (chat) {
                this.launchAgent = null;
                const session = chatSessionRoute(chat.flowId, chat.branchId, `${chat.flowId}:${chat.contextId}`);
                this.navigate(session.route, session.params, { replace: true });
                return;
            }
            const flows = visibleFlows(this._flows);
            const status = catalogStatus(this._flows, flows.length);
            if (status !== 'loading' && status !== 'refreshing') {
                const flowId = this.launchAgent;
                this.launchAgent = null;
                if (status === 'ready' && flows.some(flow => flow.flow_id === flowId)) {
                    this.navigate('flow_chat', { flowId }, { replace: true });
                } else {
                    this.navigate('agent_picker', {}, { replace: true });
                }
            }
        }
    }

    override getBaseUrl() {
        return '/flows';
    }

    override getRoutes() {
        return [];
    }

    override getServiceEffects() {
        return [createRouterEffect({ baseUrl: '/flows', routes: FLOWS_ROUTES })];
    }

    override renderRoute(routeKey: string, params: Record<string, string>) {
        if (routeKey === 'list' && this.launchAgent) {
            return html`<platform-empty-state class="loading-container" loading></platform-empty-state>`;
        }
        const sidebar = this._flowsMobile ? null : html`<flows-sidebar></flows-sidebar>`;
        switch (routeKey) {
            case 'agent_picker':
                return this.renderIsland(html`<flows-catalog-list mode="picker"></flows-catalog-list>`, {
                    sidebar, padding: 'none', contentNoScroll: true,
                });
            case 'platform_services':
                return this.renderIsland(html`<platform-services-page></platform-services-page>`, { sidebar });
            case 'flow_chat':
            case 'flow_chat_branch':
            case 'flow_chat_session':
            case 'flow_chat_branch_session':
                return this.renderIsland(chatPage(html`
                    <flows-chat-page
                        .flowId=${params.flowId}
                        .branchId=${typeof params.branchId === 'string' && params.branchId.length > 0 ? params.branchId : 'base'}
                        .sessionId=${asString(params.sessionId)}
                    ></flows-chat-page>
                `), { sidebar, padding: 'none', safeBottom: true, contentNoScroll: true });
            case 'flow_canvas':
                return editorPage(html`<flow-editor-page blank .flowId=${params.draftId} branch-id="base"></flow-editor-page>`);
            case 'flow_editor':
            case 'flow_editor_branch':
                return editorPage(html`
                    <flow-editor-page
                        .flowId=${params.flowId}
                        .branchId=${typeof params.branchId === 'string' && params.branchId.length > 0 ? params.branchId : 'base'}
                    ></flow-editor-page>
                `);
            case 'flow_evaluation':
            case 'flow_evaluation_branch':
                return evaluationPage(html`
                    <flows-evaluation-page
                        .flowId=${params.flowId}
                        .branchId=${typeof params.branchId === 'string' && params.branchId.length > 0 ? params.branchId : 'default'}
                    ></flows-evaluation-page>
                `);
            case 'agent_skills':
                return this.renderIsland(skillsPage(html`<flows-agent-skills-page></flows-agent-skills-page>`), {
                    sidebar, contentNoScroll: true,
                });
            case 'list':
            default:
                return this.renderIsland(homePage(html`<flows-home-page></flows-home-page>`), {
                    sidebar, padding: 'desktop', safeBottom: true,
                });
        }
    }

    override shouldShowAssistantLauncher(routeKey: string | null) {
        return !routeKey || !FLOW_HEADER_ASSISTANT_ROUTES.includes(routeKey);
    }

    override shouldRenderPlatformAssistant(routeKey: string | null) {
        // В полноэкранном чате плавающая кнопка перекрывает отправку и остановку.
        return !this.launchAgent && routeKey !== 'agent_picker' && (routeKey === null || !FLOW_CHAT_ROUTES.includes(routeKey));
    }

    private _editorScope() {
        const { routeKey, params } = this._routerSelect.value;
        const editor = this._editor.state;
        if (!this.isConnected || !routeKey || !FLOW_EDITOR_ROUTES.includes(routeKey)) return null;
        const flowId = routeKey === 'flow_canvas' ? params.draftId : params.flowId;
        const branchId = routeKey === 'flow_editor_branch' ? params.branchId : 'base';
        if (!flowId || !branchId || editor.flowId !== flowId || editor.currentBranchId !== branchId) return null;
        const auth = this._authSelect.value;
        if (!auth.activeCompanyId || !auth.user?.user_id) return null;
        return { flowId, branchId, auth };
    }

    private _interfaceScope() {
        const scope = this._editorScope();
        if (!scope || this._editor.state.workspace !== 'interface') return null;
        const { flowId, branchId, auth } = scope;
        const ui = this._interfaceUi.value;
        const key = interfaceDocumentKey(auth, flowId, executionBranchId(branchId));
        if (ui.documentKey !== key || !ui.history || !ui.pageId || typeof ui.selectedBlockId !== 'string') return null;
        return { key, flowId, branchId, history: ui.history, pageId: ui.pageId, blockId: ui.selectedBlockId, schema: this._interfaceSchema.lastResult };
    }

    override async getPlatformAssistantContextVariables() {
        const { routeKey, params } = this._routerSelect.value;
        const editor = this._editor.state;
        const options: LaraFlowsOptions = { request_kind: 'chat' };
        if (editor.workspace === 'interface' && routeKey && FLOW_EDITOR_ROUTES.includes(routeKey)) {
            const scope = this._interfaceScope();
            if (!scope) throw new Error('Interface document is not loaded');
            options.interfaceSelection = {
                pageId: scope.pageId,
                blockId: scope.blockId,
                dirty: interfaceDraftDirty(this._interfaceUi.value, scope.key, resolvedInterfaceConfig(editor.flowConfig, scope.branchId)),
            };
        }
        return flattenLaraFlowsContext(buildLaraFlowsContext(editor, params, options));
    }

    override render(): TemplateResult {
        const shell = renderPlatformAppShell(this);
        if (shell !== null) return shell;
        if (!this._bootstrapped) {
            return html`
                <platform-empty-state class="loading-container" loading></platform-empty-state>
            `;
        }
        return super.render();
    }
}

customElements.define('flows-app', FlowsApp);
