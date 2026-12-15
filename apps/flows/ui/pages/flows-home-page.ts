/**
 * FlowsHomePage — рабочая главная страница сервиса flows.
 */

import { rowMeta, rowTitle } from '@platform/lib/styles/shared/records.styles.js';
import type { FlowResponse } from '@platform/lib/events/wire/flows.gen.js';
import { resolveFlowCoverGradient } from '../_helpers/flow-cover-gradients.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { ControllerFor, OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { catalogCardStyles } from '@platform/lib/styles/shared/glass.styles.js';
import { buildScenarioDocumentationUrl } from '@platform/lib/utils/documentation-url.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { buildServiceEntryUrl } from '@platform/lib/utils/build-service-entry-url.js';
import { catalogCoverStyles, renderCatalogCover } from '@platform/lib/components/catalog-cover.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-help-hint.js';
import { renderAccessDenied } from '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-metric-card.js';
import { visibleFlows, catalogStatus, type CatalogStatus } from '../_helpers/flow-catalog.js';
import '../components/flows-catalog-list.js';
import { asArray, asString, isPlainObject } from '../_helpers/flows-resolvers.js';
import { AGENT_SKILL_ICON } from '../_helpers/agent-skill-map.js';
import { flowSessionRoute } from '../_helpers/flow-session-route.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

const CONNECT_ACTIONS = Object.freeze([
    Object.freeze({
        id: 'skills',
        icon: AGENT_SKILL_ICON,
        tone: 'accent',
        titleKey: 'flows_home.connect_skills_title',
        descKey: 'flows_home.connect_skills_desc',
    }),
    Object.freeze({
        id: 'mcp',
        icon: 'mcp',
        tone: 'info',
        titleKey: 'flows_home.connect_mcp_title',
        descKey: 'flows_home.connect_mcp_desc',
    }),
    Object.freeze({
        id: 'variables',
        icon: 'key',
        tone: 'warning',
        titleKey: 'flows_home.connect_variables_title',
        descKey: 'flows_home.connect_variables_desc',
    }),
    Object.freeze({
        id: 'integrations',
        icon: 'link',
        tone: 'success',
        titleKey: 'flows_home.connect_integrations_title',
        descKey: 'flows_home.connect_integrations_desc',
    }),
]);

const GUIDES = Object.freeze([
    Object.freeze({
        icon: 'workflow',
        titleKey: 'flows_home.cap_build_title',
        textKey: 'flows_home.cap_build_text',
        slug: 'create-first-agent',
    }),
    Object.freeze({
        icon: 'globe',
        titleKey: 'flows_home.cap_connect_title',
        textKey: 'flows_home.cap_connect_text',
        slug: 'connect-oauth-integrations',
    }),
    Object.freeze({
        icon: 'users',
        titleKey: 'flows_home.cap_operate_title',
        textKey: 'flows_home.cap_operate_text',
        slug: 'find-past-sessions',
    }),
    Object.freeze({
        icon: 'send',
        titleKey: 'flows_home.cap_publish_title',
        textKey: 'flows_home.cap_publish_text',
        slug: 'publish-and-operate',
    }),
]);

interface FlowHomeStats {
    flows: readonly FlowResponse[];
    flowCount: number;
    branchCount: number;
    nodeCount: number;
    activeSessionCount: number;
    bundleUpdateCount: number;
}

function resultItems(result: unknown): unknown[] {
    if (Array.isArray(result)) {
        return result;
    }
    if (isPlainObject(result) && Array.isArray(result.items)) {
        return result.items;
    }
    return [];
}

function countBranches(flows: readonly FlowResponse[]) {
    return flows.reduce((total, flow) => total + 1 + (flow.branches ? Object.keys(flow.branches).length : 0), 0);
}

function countFlowNodes(flows: readonly FlowResponse[]) {
    return flows.reduce((total, flow) => total + (flow.nodes ? Object.keys(flow.nodes).length : 0), 0);
}

function activeSessionCount(items: readonly unknown[]) {
    let total = 0;
    for (const item of items) {
        if (!isPlainObject(item)) {
            continue;
        }
        if (typeof item.status !== 'string') {
            continue;
        }
        if (['active', 'processing', 'waiting_input'].includes(item.status)) {
            total += 1;
        }
    }
    return total;
}

export class FlowsHomePage extends PlatformPage {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        mobileCatalogOpen: { type: Boolean, reflect: true, attribute: 'mobile-catalog-open' },
        _isMobile: { state: true },
    };
    declare mobileCatalogOpen: boolean;
    declare _isMobile: boolean;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        catalogCardStyles,
        catalogCoverStyles,
        css`
            :host {
                display: block;
                min-width: 0;
                color: var(--text-primary);
            }
            :host([mobile-catalog-open]) {
                display: flex;
                flex: 1;
                flex-direction: column;
                height: 100%;
                min-height: 0;
            }
            .home-scroll {
                display: flex;
                flex-direction: column;
                gap: var(--space-5);
                min-width: 0;
                box-sizing: border-box;
            }
            .mobile-catalog-shell {
                display: flex;
                flex: 1;
                min-width: 0;
                min-height: 0;
                flex-direction: column;
            }
            flows-catalog-list[mode='page'] {
                flex: 1;
                min-width: 0;
                min-height: 0;
            }
            page-header {
                flex-shrink: 0;
            }
            .catalog-actions {
                justify-content: flex-start;
                margin-bottom: var(--space-3);
                display: flex;
                align-items: center;
                gap: var(--space-2);
                flex-wrap: wrap;
            }
            platform-empty-state .catalog-actions { justify-content: center; margin: 0; }
            .metric-grid {
                display: grid;
                gap: var(--space-3);
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 140px), 1fr));
            }
            .metric-shell {
                min-height: 112px;
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .metric-shell .metric-caption {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                line-height: var(--leading-normal);
                padding: 0 var(--space-1);
            }
            .section-head {
                margin-bottom: var(--space-3);
                display: flex;
                align-items: flex-end;
                justify-content: space-between;
                gap: var(--space-3);
            }
            .section-title {
                margin: 0;
                font-size: var(--text-xl);
                line-height: var(--leading-tight);
                font-weight: var(--font-semibold);
            }
            .section-title-wrap {
                display: inline-flex;
                align-items: center;
                gap: var(--space-1);
                min-width: 0;
            }
            .section-subtitle {
                margin: var(--space-1) 0 0;
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
            .chip {
                display: inline-flex;
                align-items: center;
                min-height: 24px;
                padding: 0 var(--space-2);
                border-radius: var(--radius-md);
                color: var(--text-secondary);
                background: var(--glass-solid-medium);
                font-size: var(--text-xs);
            }
            .activity-layout {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr));
                gap: var(--space-3);
            }
            .session-list { justify-content: center; }
            .session-list,
            .readiness-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
            .session-row,
            .readiness-row {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-3);
                min-height: 54px;
                padding: var(--space-3);
                border-radius: var(--radius-md);
                background: var(--glass-solid-subtle);
                border: 1px solid var(--border-subtle);
            }
            .readiness-row-link {
                cursor: pointer;
                transition: border-color var(--motion-transition-interactive), background var(--motion-transition-interactive);
            }
            .readiness-row-link:hover {
                border-color: var(--border-strong);
                background: var(--glass-solid-medium);
            }
            .row-main {
                min-width: 0;
                display: flex;
                align-items: center;
                gap: var(--space-3);
            }
            .row-copy {
                min-width: 0;
            }
            .row-title { ${rowTitle} }
            .row-subtitle { ${rowMeta} }
            platform-empty-state { min-height: 120px; }
            @media (max-width: 767px) {
                :host([mobile-catalog-open]) {
                    overflow: hidden;
                }
                .catalog-actions {
                    display: grid;
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                }
                .flow-grid { gap: var(--space-2); }
                .flow-card {
                    display: grid;
                    grid-template-columns: minmax(0, 1fr) auto;
                    align-items: center;
                    padding: var(--space-3);
                    gap: var(--space-2);
                }
                .flow-card .card-actions { grid-area: 1 / 2; margin: 0; gap: 0; }
                .flow-card .card-desc { grid-column: 1 / -1; }
                .flow-card .card-heading { gap: var(--space-2); }
                .catalog-actions platform-button:first-child {
                    grid-column: 1 / -1;
                }
                .home-scroll {
                    padding-inline: var(--island-page-inset);
                    padding-bottom: max(var(--space-6), env(safe-area-inset-bottom, 0px));
                }
            }
        `,
    ];
    private _flows: ControllerFor<'flows/flows'>;
    private _sessions: ResourceController;
    private _resources: ResourceController;
    private _mcpServers: ResourceController;
    private _agentSkills: ResourceController;
    private _variables: ResourceController;
    private _tools: ResourceController;
    private _bundles: OpController;
    private _integrations: OpController;
    private _workItemCounts: OpController;
    private _localeSel: SelectController<string>;

    constructor() {
        super();
        this.mobileCatalogOpen = false;
        this._isMobile = false;
        this._flows = this.useResource('flows/flows');
        this._sessions = this.useResource('flows/sessions');
        this._resources = this.useResource('flows/resources');
        this._mcpServers = this.useResource('flows/mcp_servers');
        this._agentSkills = this.useResource('flows/agent_skills');
        this._variables = this.useResource('secrets/variables');
        this._tools = this.useResource('flows/tools', { autoload: false });
        this._bundles = this.useOp('flows/flow_store_bundles');
        this._integrations = this.useOp('flows/integrations_list');
        this._workItemCounts = this.useOp('worktracker/work_item_counts');
        this._localeSel = this.select((state) => {
            if (state.i18n.locale.length === 0) {
                throw new Error('flows-home-page: i18n.locale is required');
            }
            return state.i18n.locale;
        });
    }

    override connectedCallback(): void {
        super.connectedCallback();
        void this._sessions.load({ limit: 8, offset: 0 });
        void this._resources.load({ limit: 200, offset: 0 });
        void this._mcpServers.load();
        void this._agentSkills.load({ limit: 200, offset: 0 });
        void this._variables.load({ limit: 200, offset: 0 });
        this._tools.load({ limit: 1, offset: 0 });
        void this._bundles.run({});
        void this._integrations.run({});
        void this._workItemCounts.run({});
        const media = window.matchMedia('(max-width: 767px)');
        const sync = () => {
            this._isMobile = media.matches;
            if (!media.matches) this.mobileCatalogOpen = false;
        };
        this.useDomEvent(media, 'change', sync);
        sync();
    }

    _openMobileCatalog() {
        if (this._isMobile !== true) {
            return;
        }
        this.mobileCatalogOpen = true;
    }

    _closeMobileCatalog() {
        this.mobileCatalogOpen = false;
    }

    _worktrackerInboxHref() {
        return buildServiceEntryUrl('worktracker');
    }

    _openOperatorInbox() {
        window.location.assign(this._worktrackerInboxHref());
    }

    _openConnectAction(id: string) {
        if (id === 'skills') {
            this.navigate('agent_skills');
            return;
        }
        if (id === 'mcp') {
            this.openModal('flows.mcp_servers', {});
            return;
        }
        if (id === 'variables') {
            this.openModal('flows.variables', { scope: 'company' });
            return;
        }
        if (id === 'integrations') {
            this.openModal('flows.integrations', {});
            return;
        }
        throw new Error(`flows-home-page: unknown connect action "${id}"`);
    }

    _openFlowChat(flowId: string) {
        if (typeof flowId !== 'string') {
            return;
        }
        if (flowId.length === 0) {
            return;
        }
        this.navigate('flow_chat', { flowId });
    }

    _openFlowEditor(flowId: string) {
        if (typeof flowId !== 'string') {
            return;
        }
        if (flowId.length === 0) {
            return;
        }
        this.navigate('flow_editor', { flowId });
    }

    _formatDateTime(value: unknown) {
        if (typeof value !== 'string') {
            return this.t('flows_home.value_empty');
        }
        if (value.length === 0) {
            return this.t('flows_home.value_empty');
        }
        const locale = this._localeSel.value;
        if (locale !== 'ru' && locale !== 'en') {
            return this.t('flows_home.value_empty');
        }
        return formatPlatformDateTime(value, locale);
    }

    _flowStats(): FlowHomeStats {
        const flows = visibleFlows(this._flows);
        const sessions: unknown[] = asArray(this._sessions.items);
        return {
            flows,
            flowCount: flows.length,
            branchCount: countBranches(flows),
            nodeCount: countFlowNodes(flows),
            activeSessionCount: activeSessionCount(sessions),
            bundleUpdateCount: flows.filter(flow => flow.has_bundle_update === true).length,
        };
    }

    _renderHeaderActions() {
        return html`
            ${this._isMobile
                ? html`
                    <platform-button slot="actions"
                        variant="ghost"
                        icon-only
                        density="dense"
                        aria-label=${this.t('flows_home.mobile_open_catalog')}
                        @click=${() => this._openMobileCatalog()}
                    >
                        <platform-icon name="list" size="16"></platform-icon>
                    </platform-button>
                `
                : ''}
            <platform-help-hint slot="actions"
                .label=${this.t('flows_home.header_help_label')}
                .summary=${this.t('flows_home.header_help_summary')}
                .details=${this.t('flows_home.header_help_details')}
                .docHref=${'/documentation/scenarios/flows/flows-home-tour/'}
                .docLabel=${this.t('help_hints.open_scenario')}
            ></platform-help-hint>
        `;
    }

    _renderMobileCatalog() {
        return html`
            <page-header full-bleed title=${this.t('flows_home.mobile_catalog_title')}>
                <platform-button
                    slot="leading"
                    variant="ghost"
                    icon-only
                    density="dense"
                    title=${this.t('flows_home.mobile_back_home')}
                    aria-label=${this.t('flows_home.mobile_back_home')}
                    @click=${() => this._closeMobileCatalog()}
                >
                    <platform-icon name="chevron-left" size="20"></platform-icon>
                </platform-button>
            </page-header>
            <div class="mobile-catalog-shell">
                <flows-catalog-list
                    mode="page"
                    @flows-catalog-dismiss-mobile=${() => this._closeMobileCatalog()}
                ></flows-catalog-list>
            </div>
        `;
    }

    _renderCatalogActions() {
        return html`
            <div class="catalog-actions">
                <platform-button variant="primary" density=${this._isMobile ? 'touch' : 'compact'} ?block=${this._isMobile} @click=${() => this.openModal('flows.flow_create', {})}>
                    <platform-icon name="plus" size="16"></platform-icon>
                    <span>${this.t('flows_home.action_create')}</span>
                </platform-button>
                <platform-button variant="ghost" density=${this._isMobile ? 'touch' : 'compact'} ?block=${this._isMobile} @click=${() => this.openModal('flows.sessions', {})}>
                    <platform-icon name="chat" size="16"></platform-icon>
                    <span>${this.t('flows_home.action_sessions')}</span>
                </platform-button>
                <platform-button variant="ghost" data-action="operator" density=${this._isMobile ? 'touch' : 'compact'} ?block=${this._isMobile} @click=${() => this._openOperatorInbox()}>
                    <platform-icon name="inbox" size="16"></platform-icon>
                    <span>${this.t('flows_home.action_operator')}</span>
                </platform-button>
            </div>
        `;
    }

    _renderMetric(labelKey: string, value: number, captionKey: string) {
        return html`
            <div class="metric-shell">
                <platform-metric-card
                    .label=${this.t(labelKey)}
                    .value=${value}
                ></platform-metric-card>
                <div class="metric-caption">${this.t(captionKey)}</div>
            </div>
        `;
    }

    _renderMetrics(stats: FlowHomeStats) {
        return html`
            <section class="metric-grid" aria-label=${this.t('flows_home.metrics_aria')}>
                ${this._renderMetric('flows_home.metric_flows', stats.flowCount, 'flows_home.metric_flows_caption')}
                ${this._renderMetric('flows_home.metric_scenarios', stats.branchCount, 'flows_home.metric_scenarios_caption')}
                ${this._renderMetric('flows_home.metric_nodes', stats.nodeCount, 'flows_home.metric_nodes_caption')}
                ${this._renderMetric('flows_home.metric_sessions', stats.activeSessionCount, 'flows_home.metric_sessions_caption')}
                ${this._renderMetric('flows_home.metric_updates', stats.bundleUpdateCount, 'flows_home.metric_updates_caption')}
            </section>
        `;
    }

    _renderSectionHead(titleKey: string, subtitleKey: string, hintKey: string) {
        return html`
            <div class="section-head">
                <div>
                    <div class="section-title-wrap">
                        <h2 class="section-title">${this.t(titleKey)}</h2>
                        <platform-help-hint
                            .label=${this.t('help_hints.open_help')}
                            .summary=${this.t(titleKey)}
                            .details=${this.t(hintKey)}
                            .docHref=${'/documentation/scenarios/flows/flows-home-tour/'}
                            .docLabel=${this.t('help_hints.open_scenario')}
                        ></platform-help-hint>
                    </div>
                    <p class="section-subtitle">${this.t(subtitleKey)}</p>
                </div>
            </div>
        `;
    }

    _renderFlowCard(flow: FlowResponse) {
        const id = flow.flow_id;
        const imageUrl = flow.store_card_image_url ?? null;
        return html`
            <article class="flow-card catalog-card">
                <div class="card-heading">
                    ${renderCatalogCover({ name: flow.name, background: resolveFlowCoverGradient(id), imageUrl })}
                    <div class="card-info">
                        <div class="card-title card-summary" title=${flow.name}>${flow.name}</div>
                        ${this._isMobile ? nothing : html`<div class="card-meta" title=${id}>${id}</div>`}
                    </div>
                </div>
                ${flow.description ? html`<div class="card-desc card-summary">${flow.description}</div>` : nothing}
                <div class="card-actions">
                    <platform-button variant="secondary" density=${this._isMobile ? 'touch' : 'compact'} ?icon-only=${this._isMobile} data-action="open-chat"
                        aria-label=${this.t('flows_home.chat_with', { name: flow.name })}
                        @click=${() => this._openFlowChat(id)}>
                        <platform-icon name="chat" size="16"></platform-icon>
                        ${this._isMobile ? nothing : this.t('flows_home.flow_chat')}
                    </platform-button>
                    <platform-button variant="ghost" density=${this._isMobile ? 'touch' : 'compact'} ?icon-only=${this._isMobile} data-action="edit-flow"
                        aria-label=${this.t('flows_home.edit_agent', { name: flow.name })}
                        @click=${() => this._openFlowEditor(id)}>
                        <platform-icon name="edit" size="16"></platform-icon>
                        ${this._isMobile ? nothing : this.t('flows_home.flow_edit')}
                    </platform-button>
                </div>
            </article>
        `;
    }

    _renderFlowsSection(flows: readonly FlowResponse[], status: CatalogStatus) {
        if (status === 'denied') {
            return renderAccessDenied(this.t('flows_sidebar.denied'), this.t('flows_sidebar.denied_hint'),
                this.t('flows_sidebar.retry'), () => this._flows.load());
        }
        if (status === 'loading') {
            return html`<platform-empty-state loading title=${this.t('flows_sidebar.loading')}></platform-empty-state>`;
        }
        if (status === 'empty') {
            return html`
                <platform-empty-state icon="workflow" title=${this.t('flows_sidebar.empty')}
                    hint=${this.t('flows_home.flows_empty')}>
                    ${this._renderCatalogActions()}
                </platform-empty-state>
            `;
        }
        const failed = status === 'failed' || status === 'stale';
        return html`
            <section>
                ${status === 'failed' ? this._renderCatalogActions() : nothing}
                ${failed ? html`
                    <platform-empty-state icon="alert-triangle" ?compact=${status === 'stale'}
                        title=${status === 'failed' ? this.t('flows_sidebar.failed') : this.t('flows_sidebar.stale')}
                        hint=${this.t('flows_home.retry_hint')}>
                        <platform-button variant="primary" data-action="retry" @click=${() => this._flows.load()}>
                            <platform-icon name="refresh" size="16"></platform-icon>
                            ${this.t('flows_sidebar.retry')}
                        </platform-button>
                    </platform-empty-state>
                ` : nothing}
                ${flows.length > 0 ? html`
                    ${this._isMobile ? nothing : this._renderSectionHead('flows_home.flows_title', 'flows_home.flows_subtitle', 'flows_home.flows_help')}
                    ${this._renderCatalogActions()}
                    ${status === 'refreshing' ? html`<div role="status">${this.t('flows_sidebar.refreshing')}</div>` : nothing}
                    <div class="flow-grid catalog-grid">
                        ${repeat(flows, flow => flow.flow_id, flow => this._renderFlowCard(flow))}
                    </div>
                ` : nothing}
            </section>
        `;
    }

    _renderConnectCard(action: (typeof CONNECT_ACTIONS)[number], value: unknown) {
        const title = this.t(action.titleKey);
        return html`
            <article class="connect-card catalog-card">
                <div class="card-head">
                    <span class="catalog-icon tone-${action.tone}">
                        <platform-icon name=${action.icon} size="18"></platform-icon>
                    </span>
                    <div class="card-head-end">
                        <span class="metric-value">${value}</span>
                        <platform-button
                            variant="ghost"
                            density="compact"
                            icon-only
                            aria-label=${title}
                            @click=${() => this._openConnectAction(action.id)}
                        >
                            <platform-icon name="chevron-right" size="16"></platform-icon>
                        </platform-button>
                    </div>
                </div>
                <div class="card-title">${title}</div>
                <div class="card-desc">${this.t(action.descKey)}</div>
            </article>
        `;
    }

    _renderConnectSection() {
        const unavailable = this.t('flows_home.value_empty');
        const count = (resource: ResourceController) => resource.error === null && resource.listTotal !== null
            ? String(resource.listTotal) : unavailable;
        const values = {
            skills: count(this._agentSkills),
            mcp: count(this._mcpServers),
            variables: count(this._variables),
            integrations: this._integrations.error === null && this._integrations.lastResult !== null
                ? String(resultItems(this._integrations.lastResult).length) : unavailable,
        };
        return html`
            <section>
                ${this._renderSectionHead('flows_home.connect_title', 'flows_home.connect_subtitle', 'flows_home.connect_help')}
                <div class="connect-grid catalog-grid catalog-grid--compact">
                    ${repeat(CONNECT_ACTIONS, (action) => action.id, (action) => this._renderConnectCard(action, values[action.id]))}
                </div>
            </section>
        `;
    }

    _renderGuides() {
        return html`
            <section>
                ${this._renderSectionHead('flows_home.capabilities_title', 'flows_home.capabilities_subtitle', 'flows_home.capabilities_help')}
                <div class="catalog-grid catalog-grid--compact">
                    ${repeat(GUIDES, guide => guide.slug, guide => html`
                        <a class="catalog-card" target="_blank" rel="noopener"
                            href=${buildScenarioDocumentationUrl({ service: 'flows', slug: guide.slug, locale: this._localeSel.value })}>
                            <div class="card-head">
                                <span class="catalog-icon tone-accent">
                                    <platform-icon name=${guide.icon} size="18"></platform-icon>
                                </span>
                                <platform-icon name="external-link" size="16"></platform-icon>
                            </div>
                            <div class="card-title">${this.t(guide.titleKey)}</div>
                            <div class="card-desc">${this.t(guide.textKey)}</div>
                        </a>
                    `)}
                </div>
            </section>
        `;
    }

    _renderSessionRow(session: unknown) {
        if (!isPlainObject(session)) {
            throw new Error('flows-home-page: session required');
        }
        const flowId = typeof session.flow_id === 'string' ? session.flow_id : '';
        const route = flowSessionRoute(session);
        const status = typeof session.status === 'string' ? session.status : '';
        return html`
            <article class="session-row">
                <span class="row-main">
                    <span class="catalog-icon tone-info">
                        <platform-icon name="chat" size="16"></platform-icon>
                    </span>
                    <span class="row-copy">
                        <span class="row-title">${this._flows.items.find(flow => flow.flow_id === flowId)?.name ?? flowId}</span>
                        <span class="row-subtitle">${route ? this._formatDateTime(session.last_activity) : this.t('sessions_modal.incomplete')}</span>
                    </span>
                </span>
                <span class="chip">${status}</span>
                <platform-button
                    variant="ghost"
                    icon-only
                    density=${this._isMobile ? 'touch' : 'dense'}
                    aria-label=${this.t('flows_home.flow_chat')}
                    ?disabled=${!route}
                    title=${this.t(route ? 'flows_home.flow_chat' : 'sessions_modal.incomplete')}
                    @click=${() => { if (route) this.navigate(route.routeKey, route.params); }}
                >
                    <platform-icon name="chevron-right" size="16"></platform-icon>
                </platform-button>
            </article>
        `;
    }

    _renderReadinessRow(icon: string, titleKey: string, value: unknown) {
        return html`
            <div class="readiness-row">
                <span class="row-main">
                    <span class="catalog-icon tone-success">
                        <platform-icon name=${icon} size="16"></platform-icon>
                    </span>
                    <span class="row-title">${this.t(titleKey)}</span>
                </span>
                <span class="metric-value">${value}</span>
            </div>
        `;
    }

    _renderOperatorTasksRow() {
        const counts = this._workItemCounts.state;
        const totalOpen = this._workItemCounts.error === null && this._workItemCounts.lastResult !== null
            ? counts.total_open_count : this.t('flows_home.value_empty');
        return html`
            <article
                class="readiness-row readiness-row-link"
                role="button"
                tabindex="0"
                aria-label=${this.t('flows_home.ready_operator_tasks_hint')}
                @click=${() => this._openOperatorInbox()}
                @keydown=${(e: KeyboardEvent) => this._onOperatorTasksKeydown(e)}
            >
                <span class="row-main">
                    <span class="catalog-icon tone-warning">
                        <platform-icon name="inbox" size="16"></platform-icon>
                    </span>
                    <span class="row-title">${this.t('flows_home.ready_operator_tasks')}</span>
                </span>
                <span class="metric-value">${String(totalOpen)}</span>
            </article>
        `;
    }

    _onOperatorTasksKeydown(e: KeyboardEvent) {
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            this._openOperatorInbox();
        }
    }

    _renderActivitySection() {
        const sessions = asArray(this._sessions.items).slice(0, 5);
        const bundles = resultItems(this._bundles.lastResult);
        const installedBundles = bundles.filter((item) => isPlainObject(item) && item.installed === true).length;
        const toolsCount = this._tools.error === null ? this._tools.listTotal : null;
        return html`
            <section>
                ${this._renderSectionHead('flows_home.activity_title', 'flows_home.activity_subtitle', 'flows_home.activity_help')}
                <div class="activity-layout">
                    <div class="session-list">
                        ${this._sessions.error !== null
                            ? html`<platform-empty-state compact icon="alert-triangle" title=${this.t('flows_home.sessions_failed')}>
                                <platform-button variant="secondary" density="compact" @click=${() => this._sessions.load({ limit: 8, offset: 0 })}>
                                    ${this.t('flows_sidebar.retry')}
                                </platform-button>
                            </platform-empty-state>`
                            : this._sessions.loading && sessions.length === 0
                            ? html`<platform-empty-state loading></platform-empty-state>`
                            : sessions.length === 0
                                ? html`<platform-empty-state icon="chat" title=${this.t('flows_home.sessions_empty')}></platform-empty-state>`
                                : repeat(sessions, (session) => {
                                    if (!isPlainObject(session) || typeof session.session_id !== 'string' || session.session_id.length === 0) {
                                        throw new Error('flows-home-page: session_id required');
                                    }
                                    return session.session_id;
                                }, (session) => this._renderSessionRow(session))}
                    </div>
                    <div class="readiness-list">
                        ${this._renderReadinessRow('database', 'flows_home.connect_resources_title',
                            this._resources.error === null && this._resources.listTotal !== null
                                ? String(this._resources.listTotal) : this.t('flows_home.value_empty'))}
                        ${this._renderReadinessRow('box', 'flows_home.ready_bundles', this._bundles.error === null && this._bundles.lastResult !== null
                            ? String(installedBundles) : this.t('flows_home.value_empty'))}
                        ${this._renderReadinessRow('code', 'flows_home.ready_tools', toolsCount === null ? this.t('flows_home.value_empty') : String(toolsCount))}
                        ${this._renderOperatorTasksRow()}
                    </div>
                </div>
            </section>
        `;
    }

    override render(): TemplateResult {
        if (this._isMobile && this.mobileCatalogOpen) {
            return this._renderMobileCatalog();
        }
        const stats = this._flowStats();
        const status = catalogStatus(this._flows, stats.flowCount);
        return html`
            <page-header full-bleed title=${this.t(this._isMobile ? 'bottom_nav.flows' : 'flows_home.page_title')}>
                ${this._isMobile ? html`<span slot="breadcrumbs" hidden></span>` : nothing}
                ${this._renderHeaderActions()}
            </page-header>
            <div class="home-scroll">
                ${this._renderFlowsSection(stats.flows, status)}
                ${this._renderActivitySection()}
                ${this._renderConnectSection()}
                ${status === 'ready' && this._sessions.error === null && this._sessions.listTotal !== null
                    ? this._renderMetrics(stats) : nothing}
                ${this._renderGuides()}
            </div>
        `;
    }
}

customElements.define('flows-home-page', FlowsHomePage);
