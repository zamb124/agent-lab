/**
 * WorkItemDetailPage — полноценная страница задачи.
 */

import { html, css, nothing } from 'lit';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import type { ResourceController, OpController } from '@platform/lib/base/use-resource.js';
import type { WorkItemLike } from '../_helpers/work-item-detail-shared.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { readWorkItemFromParam } from '@platform/lib/utils/work-item-deeplink.js';
import {
    truncateWorkItemId,
    workItemAllowsSilentComplete,
    workItemFromEventPayload,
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
import '../components/worktracker-detail-header.js';
import '../components/sheets/worktracker-task-properties-sheet.js';
import type { PropertyValues } from 'lit';

const VALID_FROM_ROUTES = new Set(['inbox', 'my', 'board', 'queues']);

export class WorktrackerWorkItemDetailPage extends PlatformPage {
    static i18nNamespace = 'worktracker';
    declare workItemId: string;
    declare _isMobile: unknown;


    static override properties = {
        workItemId: { type: String, attribute: 'work-item-id' },
        _isMobile: { state: true },
    };

    static override styles = [
        PlatformPage.styles,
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
            .header-wrap {
                flex-shrink: 0;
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
                .shell {
                    padding: var(--island-page-inset-compact);
                }
                .breadcrumbs-wrap {
                    display: none;
                }
            }
        `,
    ];

    private _workItems: ResourceController;
    private _claimOp: OpController;
    private _completeOp: OpController;
    private _cancelOp: OpController;
    private _mql: MediaQueryList | null = null;

    constructor() {
        super();
        this.workItemId = '';
        this._isMobile = false;
        this._workItems = this.useResource('worktracker/work_items');
        this._claimOp = this.useOp('worktracker/work_item_claim');
        this._completeOp = this.useOp('worktracker/work_item_complete');
        this._cancelOp = this.useOp('worktracker/work_item_cancel');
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
                </div>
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
                        <worktracker-detail-header
                            .item=${item}
                            show-back
                            show-properties
                            .showComplete=${workItemAllowsSilentComplete(item)}
                            ?show-lifecycle-actions=${false}
                            @wt-back=${() => this._back()}
                            @wt-open-properties=${() => this._openProperties()}
                            @wt-claim=${() => this._claimOp.run({ work_item_id: this.workItemId })}
                            @wt-complete=${() => this._completeOp.run({ work_item_id: this.workItemId, resolution_text: '' })}
                            @wt-cancel=${() => this._cancelOp.run({ work_item_id: this.workItemId })}
                        ></worktracker-detail-header>
                    </div>
                ` : nothing}
                <div class="body">
                    <work-item-detail-editor
                        layout="page"
                        work-item-id=${this.workItemId}
                        active
                    ></work-item-detail-editor>
                </div>
            </div>
        `;
    }
}

customElements.define('worktracker-work-item-detail-page', WorktrackerWorkItemDetailPage);
