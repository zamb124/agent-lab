/**
 * flows-catalog-list — единый каталог flow’ов для боковой панели и мобильной главной (/flows).
 *
 * Режим `sidebar`: встроен в `flows-sidebar` (десктоп), соблюдает `collapsedSidebar`
 * как прежний `sidebar-section` + тулбар.
 * Режим `page`: полноэкранный список на мобильном корне `/flows`, тот же поиск и
 * `flow-card`, что на десктопе в сайдбаре (mobile shell 2026 — как Sync `sync-chat-list`).
 */

import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import { html, css, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { sidebarStyles, sidebarNavItemStyles, sidebarSectionStyles } from '@platform/lib/styles/shared/sidebar.styles.js';
import { toolbarShellStyles } from '@platform/lib/styles/shared/toolbar-shell.styles.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import { visibleFlows, catalogStatus, type CatalogStatus } from '../_helpers/flow-catalog.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-help-hint.js';
import '@platform/lib/components/platform-modal-search-field.js';
import '@platform/lib/components/platform-button.js';
import { renderAccessDenied } from '@platform/lib/components/platform-empty-state.js';
import './flow-card.js';
import { isPlainObject } from '../_helpers/flows-resolvers.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

function _fieldIncludesSubstring(normalizedQuery: string, value: unknown) {
    if (typeof value !== 'string' || value.length === 0) return false;
    return value.toLowerCase().includes(normalizedQuery);
}

function flowMatchesSidebarSearch(flow: unknown, normalizedQuery: string) {
    if (normalizedQuery.length === 0) return true;
    if (!isPlainObject(flow)) return false;
    if (_fieldIncludesSubstring(normalizedQuery, flow.name)) return true;
    if (_fieldIncludesSubstring(normalizedQuery, flow.flow_id)) return true;
    if (_fieldIncludesSubstring(normalizedQuery, flow.description)) return true;
    if (Array.isArray(flow.tags)) {
        for (const tag of flow.tags) {
            if (typeof tag !== 'string') continue;
            if (tag.toLowerCase().includes(normalizedQuery)) return true;
        }
    }
    const branches = flow.branches;
    if (!isPlainObject(branches)) return false;
    for (const key of Object.keys(branches)) {
        const branch = branches[key];
        if (!isPlainObject(branch)) continue;
        if (_fieldIncludesSubstring(normalizedQuery, branch.name)) return true;
    }
    return false;
}

export class FlowsCatalogList extends PlatformElement {
    static override properties: PropertyDeclarations = {
        mode: { type: String, reflect: true },
        collapsedSidebar: { type: Boolean, reflect: true, attribute: 'collapsed-sidebar' },
        _expanded: { state: true },
        _flowSearchQuery: { state: true },
    }
    declare mode: string;
    declare collapsedSidebar: boolean;
    declare _expanded: Record<string, boolean>;
    declare _flowSearchQuery: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        sidebarStyles,
        sidebarNavItemStyles,
        sidebarSectionStyles,
        toolbarShellStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                flex: 1;
                min-height: 0;
                box-sizing: border-box;
                --flows-toolbar-control-size: calc(
                    2px + (var(--space-2) * 2) + (var(--text-sm) * 1.25)
                );
            }
            .flows-catalog-root {
                display: flex;
                flex-direction: column;
                flex: 1;
                min-height: 0;
            }
            :host([mode='page']) .flows-catalog-root {
                overflow: hidden;
            }
            :host([mode='page']) .section-content.catalog-scroll {
                padding-left: var(--space-3);
                padding-right: var(--space-3);
                padding-bottom: max(var(--space-4), env(safe-area-inset-bottom, 0px));
                -webkit-overflow-scrolling: touch;
            }
            :host([mode='sidebar']) .section-header.catalog-toolbar-host {
                padding-left: var(--space-3);
                padding-right: var(--space-3);
            }
            :host([collapsed-sidebar]) .section-header.catalog-toolbar-host {
                display: none;
            }

            .flows-toolbar platform-modal-search-field {
                flex: 1;
                min-width: 0;
            }
            :host([mode='page']) .section-header.catalog-toolbar-host {
                position: sticky;
                top: 0;
                z-index: 2;
                background: var(--glass-tint-subtle);
                backdrop-filter: blur(var(--glass-blur-medium));
                -webkit-backdrop-filter: blur(var(--glass-blur-medium));
                padding-top: var(--space-3);
                padding-bottom: var(--space-2);
                border-bottom: 1px solid var(--border-subtle);
            }
            .catalog-inner-cards {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }
        `,
    ];
    private _flows: ControllerFor<'flows/flows'>;
    private _branchRemove: ControllerFor<'flows/branch_remove'>;
    private _currentFlowSel: SelectController<string | null>;

    constructor() {
        super();
        this.mode = 'sidebar';
        this.collapsedSidebar = false;
        this._expanded = {};
        this._flowSearchQuery = '';
        this._flows = this.useResource('flows/flows');
        this._branchRemove = this.useOp('flows/branch_remove');
        this._currentFlowSel = this.select((s) => {
            const flowId = s.router.params.flowId;
            return typeof flowId === 'string' ? flowId : null;
        });
    }

    _requestDismissMobile() {
        this.emit('flows-catalog-dismiss-mobile', null);
    }

    async _confirmDeleteFlow(flowId: unknown) {
        if (typeof flowId !== 'string' || flowId === '') {
            throw new Error('flows-catalog-list: flowId required');
        }
        const ok = await platformConfirm(
            this.t('flows_sidebar.delete_flow_message', { id: flowId }),
            {
                title: this.t('flows_sidebar.delete_flow_title'),
                variant: 'danger',
                confirmVariant: 'danger',
                confirmText: this.t('context_menu.delete'),
                cancelText: this.t('common.action_cancel'),
            },
        );
        if (!ok) return;
        await this._flows.remove(flowId);
    }

    async _confirmDeleteBranch(flowId: unknown, branchId: unknown) {
        if (typeof flowId !== 'string' || flowId === '') {
            throw new Error('flows-catalog-list: flowId required');
        }
        if (typeof branchId !== 'string' || branchId === '') {
            throw new Error('flows-catalog-list: branchId required');
        }
        const ok = await platformConfirm(
            this.t('flows_sidebar.delete_branch_message', { id: branchId }),
            {
                title: this.t('flows_sidebar.delete_branch_title'),
                variant: 'danger',
                confirmVariant: 'danger',
                confirmText: this.t('context_menu.delete'),
                cancelText: this.t('common.action_cancel'),
            },
        );
        if (!ok) return;
        await this._branchRemove.run({ flow_id: flowId, branch_id: branchId });
    }

    _onFlowAction(e: CustomEvent) {
        if (!isPlainObject(e.detail)) return;
        const action = e.detail.action;
        const flowId = e.detail.flowId;
        const branchId = e.detail.branchId;
        switch (action) {
            case 'chat':
                this._openFlow(flowId, branchId, 'flow_chat', 'flow_chat_branch');
                this._requestDismissMobile();
                break;
            case 'edit':
                this._openFlow(flowId, branchId, 'flow_editor', 'flow_editor_branch');
                this._requestDismissMobile();
                break;
            case 'delete':
                this._confirmDeleteFlow(flowId);
                break;
            case 'delete-branch':
                this._confirmDeleteBranch(flowId, branchId);
                break;
            case 'create-branch':
                if (typeof flowId !== 'string' || flowId === '') {
                    throw new Error('flows-catalog-list: flowId required');
                }
                this.openModal('flows.branch_create', { flowId });
                break;
            case 'toggle':
                if (typeof flowId !== 'string' || flowId === '') {
                    throw new Error('flows-catalog-list: flowId required');
                }
                this._expanded = { ...this._expanded, [flowId]: this._expanded[flowId] !== true };
                break;
        }
    }

    _openFlow(flowId: unknown, branchId: unknown, flowRoute: string, branchRoute: string) {
        if (typeof flowId !== 'string' || flowId === '') {
            throw new Error('flows-catalog-list: flowId required');
        }
        if (typeof branchId === 'string' && branchId !== '') {
            this.navigate(branchRoute, { flowId, branchId });
            return;
        }
        this.navigate(flowRoute, { flowId });
    }

    _createFlow() {
        this.openModal('flows.flow_create', {});
    }

    _onFlowSearchChange(e: CustomEvent) {
        const detail = e.detail;
        if (!isPlainObject(detail) || typeof detail.value !== 'string') {
            throw new TypeError('FlowsCatalogList._onFlowSearchChange: expected string detail.value');
        }
        this._flowSearchQuery = detail.value;
    }

    _renderStatus(status: CatalogStatus, noMatches: boolean, collapsed: boolean) {
        if (collapsed) return nothing;
        if (status === 'denied') {
            return renderAccessDenied(this.t('flows_sidebar.denied'), this.t('flows_sidebar.denied_hint'),
                this.t('flows_sidebar.retry'), () => this._flows.load());
        }
        if (status === 'loading') {
            return html`<platform-empty-state compact loading title=${this.t('flows_sidebar.loading')}></platform-empty-state>`;
        }
        if (status === 'failed' || status === 'stale') {
            return html`
                <platform-empty-state compact icon="alert-triangle"
                    title=${status === 'failed' ? this.t('flows_sidebar.failed') : this.t('flows_sidebar.stale')}>
                    <platform-button variant="secondary" density="compact" data-action="retry"
                        @click=${() => this._flows.load()}>
                        <platform-icon name="refresh" size="16"></platform-icon>
                        ${this.t('flows_sidebar.retry')}
                    </platform-button>
                </platform-empty-state>
            `;
        }
        if (status === 'refreshing') return html`<div role="status">${this.t('flows_sidebar.refreshing')}</div>`;
        if (status === 'empty') {
            return html`<platform-empty-state compact icon="workflow"
                title=${this.t('flows_sidebar.empty')} hint=${this.t('flows_sidebar.empty_hint')}>
                <platform-button variant="secondary" density="compact" data-action="refresh" @click=${() => this._flows.load()}>
                    <platform-icon name="refresh" size="16"></platform-icon>
                    ${this.t('flows_sidebar.refresh')}
                </platform-button>
            </platform-empty-state>`;
        }
        if (noMatches) {
            return html`
                <platform-empty-state compact icon="search" title=${this.t('flows_sidebar.search_empty')}>
                    <platform-button variant="secondary" density="compact" data-action="clear"
                        @click=${() => { this._flowSearchQuery = ''; }}>
                        ${this.t('flows_sidebar.clear')}
                    </platform-button>
                </platform-empty-state>
            `;
        }
        return nothing;
    }

    override render(): TemplateResult {
        const items = visibleFlows(this._flows);
        const status = catalogStatus(this._flows, items.length);
        const qNorm = this._flowSearchQuery.trim().toLowerCase();
        const filteredItems = items.filter((f) => flowMatchesSidebarSearch(f, qNorm));
        const currentFlowId = this._currentFlowSel.value;
        const cardCollapsed = this.mode === 'sidebar' && this.collapsedSidebar;

        return html`
            <div class="section flows-catalog-root">
                <div class="section-header section-header--custom catalog-toolbar-host">
                    <div
                        class="flows-toolbar toolbar-shell--flex"
                        role="group"
                        aria-label=${this.t('flows_sidebar.section_all_flows')}
                    >
                        <platform-modal-search-field
                            layout="fill"
                            .value=${this._flowSearchQuery}
                            placeholder=${this.t('flows_sidebar.search_placeholder')}
                            @change=${this._onFlowSearchChange}
                        >
                            <platform-help-hint
                                slot="suffix"
                                .label=${this.t('flows_sidebar.catalog_help_label')}
                                .summary=${this.t('flows_sidebar.catalog_help_summary')}
                                .details=${this.t('flows_sidebar.catalog_help_details')}
                                .docHref=${'/documentation/scenarios/flows/flows-home-tour/'}
                                .docLabel=${this.t('help_hints.open_scenario')}
                            ></platform-help-hint>
                        </platform-modal-search-field>
                        <platform-button
                            variant="primary"
                            icon-only
                            density="dense"
                            aria-label=${this.t('flows_sidebar.create_flow_tooltip')}
                            title=${this.t('flows_sidebar.create_flow_tooltip')}
                            data-action="create-flow"
                            @click=${this._createFlow}
                        >
                            <platform-icon name="plus" size="16"></platform-icon>
                        </platform-button>
                    </div>
                </div>
                <div class="section-content catalog-scroll catalog-inner-cards">
                    ${this._renderStatus(status, filteredItems.length === 0, cardCollapsed)}
                    ${repeat(filteredItems, flow => flow.flow_id, flow => html`
                        <flow-card
                            .flow=${flow}
                            ?active=${flow.flow_id === currentFlowId}
                            ?expanded=${this._expanded[flow.flow_id] === true}
                            ?collapsed=${cardCollapsed}
                            @flow-action=${this._onFlowAction}
                        ></flow-card>
                    `)}
                </div>
            </div>
        `;
    }
}

customElements.define('flows-catalog-list', FlowsCatalogList);
