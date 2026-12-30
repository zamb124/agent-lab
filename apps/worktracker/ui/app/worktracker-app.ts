/**
 * WorktrackerApp — корневой компонент сервиса задач (`/worktracker`).
 */

import { dismissTaskPanel } from '@platform/lib/components/work-item-notes.js';
import { html, css } from 'lit';
import { PlatformApp } from '@platform/lib/base/PlatformApp.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController } from '@platform/lib/base/use-resource.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { createRouterEffect } from '@platform/lib/events/effects/router.effect.js';

import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { boardsResource, boardCreateForm } from '../events/resources/boards.resource.js';
import {
    workQueuesResource,
    workQueueMembersListOp,
    workQueueMemberAddOp,
    workQueueMemberRemoveOp,
} from '@platform/lib/events/resources/work-queues.resource.js';
import { WorktrackerUiEvents } from '../events/types.js';
import {
    replaceWorkItemUrl,
    readWorkItemIdFromLocation,
    readWorkItemIdFromPathname,
    hasWorkItemPanelQuery,
} from '@platform/lib/utils/work-item-deeplink.js';
import { buildWorktrackerAssistantContext } from '../_helpers/platform-assistant-context.js';

import '../components/worktracker-sidebar.js';
import '../components/work-item-detail-panel.js';
import '../pages/inbox-page.js';
import '../pages/my-tasks-page.js';
import '../pages/board-page.js';
import '../pages/queues-page.js';
import '../pages/queue-detail-page.js';
import '../pages/work-item-detail-page.js';
import '@platform/lib/components/worktracker-work-item-create-modal.js';
import '../modals/board-create-modal.js';
import '../modals/board-settings-modal.js';
import '../components/sheets/worktracker-task-properties-sheet.js';

const WORKTRACKER_ROUTES = [
    { key: 'inbox',            path: '',                              titleKey: 'routes.inbox' },
    { key: 'my',               path: 'my',                            parent: 'inbox', titleKey: 'routes.my' },
    { key: 'board',            path: 'board',                         parent: 'inbox', titleKey: 'routes.board' },
    { key: 'queues',           path: 'queues',                        parent: 'inbox', titleKey: 'routes.queues' },
    { key: 'queue_detail',     path: 'queues/:workQueueId',           parent: 'queues', titleKey: 'routes.queue_detail' },
    { key: 'work_item_detail', path: 'tasks/:workItemId',             parent: 'inbox', titleKey: 'routes.work_item_detail' },
];

const WORKTRACKER_BOTTOM_NAV_ITEMS = [
    { key: 'inbox',   routeKey: 'inbox',  icon: 'inbox',      labelKey: 'bottom_nav.inbox' },
    { key: 'board',   routeKey: 'board',  icon: 'list-check', labelKey: 'bottom_nav.board' },
    { key: 'profile', sheet: 'platform.service_switcher', icon: 'user', labelKey: 'bottom_nav.profile' },
];

export class WorktrackerApp extends PlatformApp {
    static defaultI18nNamespace = 'worktracker';
    static bottomNavHideOnRoutes = ['work_item_detail'];
    static platformAssistant = {
        branchId: 'worktracker',
        serviceId: 'worktracker',
        showLauncher: true,
    };

    static factories = [
        platformFileCreateOp,
        boardCreateForm,
        boardsResource,
        workQueuesResource,
        workQueueMembersListOp,
        workQueueMemberAddOp,
        workQueueMemberRemoveOp,
    ];

    static override properties = {
        ...PlatformApp.properties,
        _detailWorkItemId: { state: true },
    };

    static override styles = [
        PlatformApp.styles,
        css`
            .workspace {
                flex: 1;
                min-width: 0;
                min-height: 0;
                display: grid;
                grid-template-columns: minmax(0, 1fr);
                container: task-area / inline-size;
            }
            .workspace.detail-open {
                grid-template-columns: minmax(0, 1fr) minmax(0, 1.65fr);
            }
            .detail-open > .main {
                padding-inline-end: 0;
            }
            work-item-detail-panel {
                margin: var(--island-gutter);
                margin-inline-start: 0;
                grid-column: 2;
                grid-row: 1;
            }
            @container task-area (max-width: 46rem) {
                .detail-open > .main { display: none; }
                work-item-detail-panel {
                    grid-column: 1 / -1;
                    margin-inline-start: var(--island-gutter);
                }
            }
        `,
    ];

    declare _detailWorkItemId: string;
    private _countsOp: OpController;
    private _routeSel: SelectController<unknown>;

    constructor() {
        super();
        this._detailWorkItemId = '';
        this._countsOp = this.useOp('worktracker/work_item_counts');
        this._routeSel = this.select((state) => state.router.routeKey);
        this.useEvent(WorktrackerUiEvents.DETAIL_OPEN, (event: PlatformEvent) => {
            this._openWorkItemDetailPanel(event.payload);
        });
        this.useEvent(CoreEvents.PLATFORM_WORK_ITEM_DETAIL_OPEN_REQUESTED, (event: PlatformEvent) => {
            this._openWorkItemDetailPanel(event.payload);
        });
        this.useEvent(WorktrackerUiEvents.DETAIL_CLOSE, () => {
            this._detailWorkItemId = '';
            replaceWorkItemUrl('');
        });
        this.useEvent(CoreEvents.ROUTER_ROUTE_CHANGED, (event: PlatformEvent) => {
            const payload = event.payload;
            if (!isPlainRecord(payload) || !this._detailWorkItemId || (payload.routeKey !== 'work_item_detail'
                && readWorkItemIdFromLocation(window.location) === this._detailWorkItemId)) {
                return;
            }
            this._detailWorkItemId = '';
            replaceWorkItemUrl('');
        });
    }

    private _onWorkspaceKey(event: KeyboardEvent) {
        if (this._detailWorkItemId && dismissTaskPanel(event)) this.dispatch(WorktrackerUiEvents.DETAIL_CLOSE, null);
    }

    private _openWorkItemDetailPanel(payload: unknown) {
        if (!isPlainRecord(payload) || typeof payload.work_item_id !== 'string' || payload.work_item_id.length === 0) {
            throw new Error('WorktrackerApp: work_item_detail_open requires work_item_id');
        }
        const workItemId = payload.work_item_id;
        const routeKey = this._routeSel.value;
        if (routeKey === 'work_item_detail') {
            return;
        }
        this._detailWorkItemId = workItemId;
        if (readWorkItemIdFromLocation(window.location) !== workItemId) replaceWorkItemUrl(workItemId);
        void this.updateComplete.then(() => {
            const main = this.renderRoot.querySelector<HTMLElement>('.workspace > .main');
            if (main && !main.offsetWidth) this.renderRoot.querySelector<HTMLElement>('work-item-detail-panel')?.focus();
        });
    }

    override async connectedCallback(): Promise<void> {
        await super.connectedCallback();
        if (typeof window === 'undefined' || typeof window.location === 'undefined') {
            return;
        }
        const location = window.location;
        const fromPath = readWorkItemIdFromPathname(location.pathname);
        if (fromPath.length > 0) {
            return;
        }
        if (hasWorkItemPanelQuery(location)) {
            const workItemId = readWorkItemIdFromLocation(location);
            this.dispatch(
                CoreEvents.ROUTER_NAVIGATE_REQUESTED,
                {
                    routeKey: 'work_item_detail',
                    params: { workItemId },
                    replace: true,
                },
                { source: 'local' },
            );
            return;
        }
        const workItemId = readWorkItemIdFromLocation(location);
        if (workItemId.length > 0) {
            this._detailWorkItemId = workItemId;
        }
    }

    getBottomNavItems() {
        const totalOpen = this._countsOp.state.total_open_count;
        const badge = typeof totalOpen === 'number' && totalOpen > 0 ? totalOpen : undefined;
        return WORKTRACKER_BOTTOM_NAV_ITEMS.map((item) => (
            item.key === 'inbox' ? { ...item, badge } : item
        ));
    }

    override getBaseUrl() { return '/worktracker'; }

    override getRoutes() { return []; }

    override getServiceEffects() {
        return [
            createRouterEffect({ baseUrl: '/worktracker', routes: WORKTRACKER_ROUTES }),
        ];
    }

    override shouldRenderPlatformAssistant(_routeKey: string | null) {
        return true;
    }

    override async getPlatformAssistantContextVariables(routeKey: string, params: Record<string, string>) {
        return buildWorktrackerAssistantContext(routeKey, params, this._detailWorkItemId);
    }

    private _renderPage(routeKey: string | null, params: Record<string, string>) {
        switch (routeKey) {
            case 'my':
                return html`<worktracker-my-tasks-page .selectedId=${this._detailWorkItemId}></worktracker-my-tasks-page>`;
            case 'board':
                return html`<worktracker-board-page></worktracker-board-page>`;
            case 'queues':
                return html`<worktracker-queues-page></worktracker-queues-page>`;
            case 'queue_detail':
                return html`<worktracker-queue-detail-page work-queue-id=${params.workQueueId}></worktracker-queue-detail-page>`;
            case 'work_item_detail':
                return html`<worktracker-work-item-detail-page work-item-id=${params.workItemId}></worktracker-work-item-detail-page>`;
            case 'inbox':
            default:
                return html`<worktracker-inbox-page></worktracker-inbox-page>`;
        }
    }

    override renderRoute(routeKey: string | null, params: Record<string, string>) {
        const isTaskDetail = routeKey === 'work_item_detail';
        const detailOpen = !isTaskDetail
            && typeof this._detailWorkItemId === 'string'
            && this._detailWorkItemId.length > 0;
        return html`
            <div class="sidebar"><worktracker-sidebar></worktracker-sidebar></div>
            <div @keydown=${this._onWorkspaceKey} class="workspace ${detailOpen ? 'detail-open' : ''}">
                ${this.renderIsland(this._renderPage(routeKey, params), { padding: isTaskDetail ? 'none' : 'md', masterPane: detailOpen })}
                ${detailOpen ? html`
                    <work-item-detail-panel
                        tabindex="-1" panel-open
                        work-item-id=${this._detailWorkItemId}
                    ></work-item-detail-panel>
                ` : null}
            </div>
        `;
    }
}

customElements.define('worktracker-app', WorktrackerApp);
