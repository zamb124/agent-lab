/**
 * WorkItemDetailPage — полноценная страница задачи.
 */

import { html, css, nothing } from 'lit';
import { changeHighlight } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import type { ResourceController, OpController } from '@platform/lib/base/use-resource.js';
import type { WorkItemLike } from '../_helpers/work-item-detail-shared.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { readWorkItemFromParam } from '@platform/lib/utils/work-item-deeplink.js';
import {
    canClaimWorkItem,
    truncateWorkItemId,
    workItemFromEventPayload,
    workItemPropertyValues,
} from '../_helpers/work-item-detail-shared.js';
import {
    WORK_ITEM_EVENTS,
    WORK_ITEM_MUTATION_SUCCEEDED,
} from '@platform/lib/events/resources/work-items.resource.js';
import '@platform/lib/components/platform-breadcrumbs.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import '../components/work-item-detail-editor.js';
import '@platform/lib/components/platform-button.js';
import { workItemStateStyles } from '@platform/lib/styles/shared/work-item-state.styles.js';
import { isWorkItemState } from '@platform/lib/utils/work-item-display.js';
import '../components/sheets/worktracker-task-properties-sheet.js';
import type { PropertyValues } from 'lit';

const VALID_FROM_ROUTES = new Set(['inbox', 'my', 'board', 'queues']);

export class WorktrackerWorkItemDetailPage extends PlatformPage {
    static i18nNamespace = 'worktracker';
    declare workItemId: string;
    declare _isMobile: boolean;


    static override properties = {
        workItemId: { type: String, attribute: 'work-item-id' },
        _isMobile: { state: true },
    };

    static override styles = [
        PlatformPage.styles,
        changeStyles,
        workItemStateStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                min-width: 0;
                width: 100%;
                height: 100%;
            }
            .shell {
                display: flex;
                flex-direction: column;
                flex: 1 1 auto;
                min-height: 0;
                min-width: 0;
                overflow: visible;
                width: 100%;
                max-width: none;
                margin: 0;
                padding: var(--island-page-inset);
                box-sizing: border-box;
                gap: var(--space-3);
            }
            .breadcrumbs-wrap {
                flex-shrink: 0;
            }
            .header-wrap, .state-label {
                display: flex;
                align-items: center;
                gap: var(--space-2);
            }
            .header-wrap {
                flex-shrink: 0;
                flex-wrap: wrap;
                justify-content: space-between;
            }
            .state-label {
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .body {
                flex: 1 1 auto;
                min-height: 0;
                min-width: 0;
                overflow: visible;
                width: 100%;
            }
            .body work-item-detail-editor {
                width: 100%;
                min-width: 0;
            }
            .center {
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: var(--space-3);
                padding: var(--space-8);
                color: var(--text-secondary);
                text-align: center;
            }
            @media (max-width: 767px) {
                .breadcrumbs-wrap {
                    display: none;
                }
            }
        `,
    ];

    private _workItems: ResourceController;
    private readonly viewer = this.select(state => state.auth.user?.user_id);
    private _claimOp: OpController;
    private _mql: MediaQueryList | null = null;

    constructor() {
        super();
        this.workItemId = '';
        this._isMobile = false;
        this._workItems = this.useResource('worktracker/work_items');
        this._claimOp = this.useOp('worktracker/work_item_claim');
        this._onMqlChange = this._onMqlChange.bind(this);

        const syncItem = (event: PlatformEvent) => {
            const item = workItemFromEventPayload(event.payload);
            if (!item || item.work_item_id !== this.workItemId) {
                return;
            }
            this.requestUpdate();
        };
        this.useEvent(this._workItems.resource.events.ITEM_LOADED, syncItem);
        this.useEvent(this._workItems.resource.events.UPDATED, syncItem);
        for (const eventType of WORK_ITEM_MUTATION_SUCCEEDED) {
            this.useEvent(eventType, syncItem);
        }
        for (const eventType of WORK_ITEM_EVENTS) {
            this.useEvent(eventType, syncItem);
        }
    }

    override connectedCallback() {
        super.connectedCallback();
        if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
            this._mql = window.matchMedia('(max-width: 767px)');
            this._isMobile = this._mql.matches;
            this._mql.addEventListener('change', this._onMqlChange);
        }
        if (typeof this.workItemId === 'string' && this.workItemId.length > 0) {
            this._workItems.get(this.workItemId);
        }
    }

    override disconnectedCallback() {
        super.disconnectedCallback();
        if (this._mql) {
            this._mql.removeEventListener('change', this._onMqlChange);
        }
    }

    private _onMqlChange(event: MediaQueryListEvent) {
        this._isMobile = event.matches;
    }

    override updated(changed: PropertyValues<this>) {
        super.updated(changed);
        if (changed.has('workItemId') && typeof this.workItemId === 'string' && this.workItemId.length > 0) {
            this._workItems.get(this.workItemId);
        }
    }

    private _item(): WorkItemLike | null {
        if (!this.workItemId) {
            return null;
        }
        const cached = this._workItems.byId[this.workItemId];
        if (isPlainRecord(cached)) {
            return cached;
        }
        return null;
    }

    private _fromRouteKey() {
        if (typeof window === 'undefined' || typeof window.location === 'undefined') {
            return 'inbox';
        }
        const from = readWorkItemFromParam(window.location);
        if (from.length > 0 && VALID_FROM_ROUTES.has(from)) {
            return from;
        }
        return 'inbox';
    }

    private _back() {
        if (typeof window !== 'undefined' && window.history.length > 1) {
            window.history.back();
            return;
        }
        this.navigate(this._fromRouteKey());
    }

    private _openProperties() {
        this.openBottomSheet('worktracker.task_properties', { workItemId: this.workItemId });
    }

    override render() {
        if (typeof this.workItemId !== 'string' || this.workItemId.length === 0) {
            return html`
                <div class="center">
                    <platform-icon name="info" size="32"></platform-icon>
                    <p>${this.t('detail_page.no_id')}</p>
                </div>
            `;
        }

        const item = this._item();
        const loading = !item && this._workItems.isBusy(this.workItemId);
        const titleLabel = item && typeof item.title === 'string' && item.title.length > 0
            ? item.title
            : truncateWorkItemId(this.workItemId);

        if (loading) {
            return html`
                <platform-empty-state loading></platform-empty-state>
            `;
        }

        if (!item) {
            return html`
                <div class="center">
                    <platform-icon name="info" size="32"></platform-icon>
                    <h2>${this.t('detail_page.not_found')}</h2>
                </div>
            `;
        }

        return html`
            <div class="shell">
                <div class="breadcrumbs-wrap">
                    <platform-breadcrumbs current-label=${titleLabel}></platform-breadcrumbs>
                </div>
                ${this._isMobile ? html`
                    <div class="header-wrap">
                        <platform-button icon="arrow-left" icon-only variant="ghost"
                            aria-label=${this.t('detail_page.back')} @click=${this._back}></platform-button>
                        ${canClaimWorkItem(item, this.viewer.value) ? html`
                            <platform-button icon="user-plus" variant="primary" aria-label=${this.t('detail_panel.claim')}
                                @click=${() => this._claimOp.run({ work_item_id: this.workItemId })}></platform-button>
                        ` : isWorkItemState(item.state) ? html`
                            <span class="state-label">
                                <span class="state-dot" data-state=${item.state} aria-hidden="true"></span>
                                ${this.t(`work_item_badge.state.${item.state}`, null, 'platform')}
                            </span>
                        ` : nothing}
                        <platform-button icon="settings" variant="ghost"
                            ?data-remote-change=${changeHighlight(this.workItemId, JSON.stringify(workItemPropertyValues(item)))}
                            aria-label=${this.t('detail_page.open_properties')}
                            @click=${this._openProperties}></platform-button>
                    </div>
                ` : nothing}
                <div class="body">
                    <work-item-detail-editor
                        layout="page"
                        .hideInspector=${this._isMobile}
                        work-item-id=${this.workItemId}
                        active
                    ></work-item-detail-editor>
                </div>
            </div>
        `;
    }
}

customElements.define('worktracker-work-item-detail-page', WorktrackerWorkItemDetailPage);
