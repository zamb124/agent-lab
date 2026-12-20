/**
 * FlowCard - карточка flow в sidebar
 * Expandable с отображением веток (branches)
 */
import type { FlowResponse } from '@platform/lib/events/wire/flows.gen.js';
import { catalogCoverStyles, renderCatalogCover } from '@platform/lib/components/catalog-cover.js';
import { sectionCaption } from '@platform/lib/styles/shared/records.styles.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-empty-state.js';
import './branch-item.js';
import { isPlainObject } from '../_helpers/flows-resolvers.js';
import { resolveFlowCoverGradient } from '../_helpers/flow-cover-gradients.js';
import { glassStyles } from '@platform/lib/styles/shared/glass.styles.js';
import type {CSSResultGroup, PropertyDeclarations, TemplateResult} from 'lit';

export class FlowCard extends PlatformElement {
    static i18nNamespace = 'flows';

    static override properties: PropertyDeclarations = {
        flow: { type: Object },
        active: { type: Boolean, reflect: true },
        expanded: { type: Boolean, reflect: true },
        collapsed: { type: Boolean, reflect: true },
    }
    declare flow: FlowResponse | null;
    declare active: boolean;
    declare expanded: boolean;
    declare collapsed: boolean;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        glassStyles,
        catalogCoverStyles,
        css`
            :host {
                display: block;
            }

            .flow-card {
                border-radius: var(--radius-xl);
                background: transparent;
                border: 1px solid transparent;
                transition: var(--motion-transition-interactive);
                overflow: visible;
            }

            .flow-card:hover {
                background: var(--glass-solid-medium);
                border-color: var(--border-subtle);
            }

            .flow-card.expanded {
                background: var(--glass-solid-medium);
                border-color: var(--glass-border-medium);
                box-shadow: var(--glass-shadow-subtle);
            }

            .flow-card.active {
                background: var(--accent-subtle);
                border-color: var(--accent);
            }

            .flow-actions {
                display: flex;
                align-items: center;
                gap: var(--space-1);
                padding: var(--space-1);
            }

            .flow-header {
                flex: 1;
                min-width: 0;
            }

            .employee-avatar-badge {
                position: absolute;
                right: 0;
                bottom: 0;
                width: var(--flows-employee-badge-size);
                height: var(--flows-employee-badge-size);
                display: flex;
                align-items: center;
                justify-content: center;
                border-radius: var(--radius-full);
                background: var(--glass-solid-strong);
                border: 1.5px solid var(--flows-employee-badge-ring);
                box-shadow: var(--flows-employee-badge-glow);
                color: var(--accent);
                pointer-events: none;
                transform: translate(25%, 25%);
            }

            .flow-info {
                flex: 1;
                min-width: 0;
                overflow: hidden;
            }

            .flow-name {
                font-size: var(--text-sm);
                font-weight: var(--font-medium);
                color: var(--text-primary);
                line-height: 1.4;
                display: -webkit-box;
                -webkit-line-clamp: 2;
                -webkit-box-orient: vertical;
                overflow: hidden;
            }

            .flow-card.active .flow-name {
                color: var(--accent);
                font-weight: var(--font-semibold);
            }

            .flow-subid {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                margin-top: 2px;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }

            .flow-meta {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                margin-top: 2px;
                min-width: 0;
            }

            .bundle-update-indicator {
                width: 8px;
                height: 8px;
                border-radius: 50%;
                background: var(--warning);
                box-shadow: var(--flows-bundle-update-shadow);
                flex-shrink: 0;
            }

            .expand-icon {
                transition: transform var(--motion-duration-micro) var(--motion-ease-standard);
            }

            .expand-icon.expanded { transform: rotate(90deg); }
            @media (prefers-reduced-motion: reduce) {
                .expand-icon { transition: none; }
            }

            .flow-details {
                padding: 0 var(--space-4) var(--space-4);
            }

            .branches-section {
                border-radius: var(--radius-lg);
                padding: var(--space-3);
            }

            .branches-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                margin-bottom: var(--space-2);
            }

            .branches-title { ${sectionCaption} }

            .branches-list {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
            }

            :host([collapsed]) {
                display: flex;
                justify-content: center;
                width: 100%;
                min-width: 0;
                overflow: visible;
            }

            :host([collapsed]) .flow-info,
            :host([collapsed]) .flow-actions > platform-button:not(.flow-header),
            :host([collapsed]) .flow-details {
                display: none;
            }

            :host([collapsed]) .flow-actions {
                padding: 0;
                justify-content: center;
            }
            :host([collapsed]) .flow-header {
                flex: none;
            }

            :host([collapsed]) .flow-card {
                border-radius: var(--radius-lg);
                box-sizing: border-box;
                width: 100%;
                max-width: calc(var(--platform-bottom-nav-tap-target) + 2px);
                margin-inline: auto;
                overflow: visible;
            }

        `,
    ];

    constructor() {
        super();
        this.flow = null;
        this.active = false;
        this.expanded = false;
        this.collapsed = false;
    }

    _getBranches() {
        const branches = this._requireFlow().branches;
        if (branches === undefined) return [];
        if (!isPlainObject(branches)) throw new Error('flow-card: branches required');
        return Object.entries(branches).map(([id, branch]) => {
            if (!isPlainObject(branch)) throw new Error('flow-card: invalid branch');
            return { id, name: branch.name, description: branch.description };
        });
    }

    _requireFlow(): FlowResponse {
        const flow = this.flow;
        if (flow === null) {
            throw new Error('flow-card: flow required');
        }
        return flow;
    }

    _emitAction(action: string, e: Event, branchId: string | null = null) {
        e?.stopPropagation();
        this.emit('flow-action', {
            action,
            flowId: this._requireFlow().flow_id,
            branchId,
        });
    }

    override render(): TemplateResult | typeof nothing {
        if (!this.flow) return nothing;

        const cardClass = [
            'flow-card',
            this.expanded ? 'expanded' : '',
            this.active ? 'active' : '',
        ].filter((part) => part.length > 0).join(' ');

        const expandClass = [
            'expand-icon',
            this.expanded ? 'expanded' : '',
        ].filter((part) => part.length > 0).join(' ');

        const branches = this._getBranches();
        const chatTitle = this.t('flow_card.open_chat_title');
        const editTitle = this.t('flow_card.edit_title');
        const deleteTitle = this.t('flow_card.delete_title');
        const addBranchTitle = this.t('flow_card.add_branch_title');
        const employee = this.flow.employee;
        const employeeEnabled = isPlainObject(employee) && employee.enabled === true;
        const employeeBadgeTitle = this.t('flow_card.employee_badge_title');

        return html`
            <div class=${cardClass} data-flow-id=${this.flow.flow_id}>
                <div class="flow-actions">
                    <platform-button class="flow-header" variant="ghost" density=${this.collapsed ? 'touch' : 'compact'}
                        ?block=${!this.collapsed} ?icon-only=${this.collapsed}
                        title=${this.flow.name}
                        data-action="open-chat" aria-label=${chatTitle + ' · ' + this.flow.name}
                        @click=${(e: Event) => this._emitAction('chat', e)}>
                        ${renderCatalogCover({
                            name: this.flow.name,
                            background: resolveFlowCoverGradient(this.flow.flow_id),
                            imageUrl: this.flow.store_card_image_url ?? null,
                            density: this.collapsed ? 'dense' : 'compact',
                            badge: employeeEnabled ? html`
                                <span class="employee-avatar-badge" title=${employeeBadgeTitle}>
                                    <platform-icon name="ai" size="10"></platform-icon>
                                </span>` : undefined,
                        })}
                        <div class="flow-info">
                            <div class="flow-name">${this.flow.name}</div>
                            <div class="flow-meta">
                                <div class="flow-subid">${this.flow.flow_id}</div>
                                ${this.flow.has_bundle_update
                                    ? html`<span
                                        class="bundle-update-indicator"
                                        title=${this.t('flow_card.bundle_update_available')}
                                    ></span>`
                                    : ''}
                            </div>
                        </div>
                    </platform-button>
                    <platform-button variant="ghost" density="dense" icon-only data-action="edit-flow"
                        aria-label=${editTitle + ' · ' + this.flow.name}
                        @click=${(e: Event) => this._emitAction('edit', e)}>
                        <platform-icon name="edit" size="16"></platform-icon>
                    </platform-button>
                    <platform-button variant="ghost" density="dense" icon-only data-action="toggle-branches"
                        aria-label=${this.t('flow_card.branches_title') + ' · ' + this.flow.name}
                        aria-expanded=${String(this.expanded)}
                        @click=${(e: Event) => this._emitAction('toggle', e)}>
                        <platform-icon class=${expandClass} name="chevron-right" size="16"></platform-icon>
                    </platform-button>
                </div>

                ${this.expanded && !this.collapsed ? html`
                    <div class="flow-details">
                        <div class="branches-section glass-subtle">
                            <div class="branches-header">
                                <span class="branches-title">${this.t('flow_card.branches_title')}</span>
                                <platform-button
                                    variant="ghost"
                                    icon-only
                                    density="dense"
                                    aria-label=${addBranchTitle}
                                    @click=${(e: CustomEvent) => this._emitAction('create-branch', e)}
                                >
                                    <platform-icon name="plus" size="12"></platform-icon>
                                </platform-button>
                            </div>

                            ${branches.length > 0 ? html`
                                <div class="branches-list">
                                    ${branches.map((br) => html`
                                        <branch-item
                                            .branch=${br}
                                            .flowId=${this._requireFlow().flow_id}
                                            @branch-action=${(e: CustomEvent) => this._emitAction(e.detail.action, e, br.id)}
                                        ></branch-item>
                                    `)}
                                </div>
                            ` : html`
                                <platform-empty-state compact icon="git-branch" title=${this.t('flow_card.no_branches')}></platform-empty-state>
                            `}
                        </div>
                        <platform-button variant="ghost" density="compact" data-action="delete-flow"
                            aria-label=${deleteTitle + ' · ' + this.flow.name}
                            @click=${(e: Event) => this._emitAction('delete', e)}>
                            <platform-icon name="trash" size="14"></platform-icon>
                            ${deleteTitle}
                        </platform-button>
                    </div>
                ` : ''}
            </div>
        `;
    }
}

customElements.define('flow-card', FlowCard);
