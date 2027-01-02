/**
 * NetworkleTasksPage — first-class workspace задач namespace (WorkItem kind=networkle_activity).
 */

import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { cardFrame } from '@platform/lib/styles/shared/glass.styles.js';
import { dismissTaskPanel } from '@platform/lib/components/work-item-notes.js';
import { html, css, nothing } from 'lit';
import { NetworkleNamespacePage } from './networkle-namespace-page.js';
import type { ServiceNavigator } from '@platform/lib/utils/linked-objects.js';
import { isMobileViewport } from '@platform/lib/utils/work-item-deeplink.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-breadcrumbs.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';
import { focusWorkItemRow, renderEmptyWorkItems } from '@platform/lib/components/platform-work-item-row.js';
import '@platform/lib/components/platform-work-item-board.js';
import type { PlatformWorkItemBoard } from '@platform/lib/components/platform-work-item-board.js';
import '@platform/lib/components/platform-work-item-detail.js';
import '../modals/activity-task-create-modal.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    PropertyValues,
    TemplateResult,
} from 'lit';

export class NetworkleTasksPage extends NetworkleNamespacePage {
    static override properties: PropertyDeclarations = {
        ...NetworkleNamespacePage.properties,
        _viewMode: { state: true },
        _selectedId: { state: true },
    };
    declare _viewMode: 'list' | 'board';
    declare _selectedId: string;

    static override styles: CSSResultGroup = [
        NetworkleNamespacePage.styles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                height: 100%;
            }
            .page {
                container: tasks / inline-size;
                display: flex;
                flex-direction: column;
                padding: 0;
                min-height: 0;
                flex: 1;
            }
            .workspace {
                display: grid;
                grid-template-columns: minmax(0, 1fr) minmax(320px, 400px);
                gap: var(--space-4);
                min-height: 0;
                flex: 1;
            }
            .workspace:not(:has(.panel)) { grid-template-columns: minmax(0, 1fr); }
            @container tasks (max-width: 44rem) {
                .workspace { grid-template-columns: minmax(0, 1fr); }
                .workspace:has(.panel) .main { display: none; }
            }
            .main {
                min-width: 0;
                min-height: 0;
                overflow: auto;
            }
            .panel {
                ${cardFrame}
                min-height: 0;
                border: 1px solid var(--glass-border-subtle);
                overflow: hidden;
                background: var(--bg-elevated);
            }
        `,
    ];

    private readonly changes = new ChangedEntries(this);
    private readonly _workItems = this.useResource('worktracker/work_items', { autoload: false });
    private readonly _routeTaskId = this.select(state => {
        const id = state.router.params?.workItemId;
        return state.router.routeKey === 'task' && typeof id === 'string' ? id : '';
    });
    private readonly _companyId = this.select(state => state.auth.user?.company_id);
    private _lastCompany: string | undefined;
    private _lastNs: string | null = null;

    constructor() {
        super();
        this._viewMode = 'list';
        this._selectedId = '';
    }

    override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        const company = this._companyId.value;
        if (!company || this._routeTaskId.value) {
            this._lastCompany = undefined;
            return;
        }
        const ns = this._networkleNamespaceSel.value;
        if (company !== this._lastCompany || ns !== this._lastNs) {
            this._lastCompany = company;
            this._lastNs = ns;
            this._closePanel();
            // The namespace effect can settle in the same turn as the first render.
            queueMicrotask(() => {
                if (this.isConnected && !this._routeTaskId.value && this._companyId.value === company
                    && this._networkleNamespaceSel.value === ns) this._reload();
            });
        }
    }

    _reload() {
        const namespace = this._networkleNamespaceSel.value;
        const query: Record<string, unknown> = {
            kind: 'networkle_activity',
            limit: 100,
            offset: 0,
        };
        if (typeof namespace === 'string' && namespace.length > 0) {
            query.namespace = namespace;
        }
        this._workItems.load(query);
    }

    _openCreate() {
        // Пустой namespace («Все пространства») легален: модалка даст выбор.
        const namespace = this._networkleNamespaceSel.value ?? '';
        this.openModal('networkle.activity_task_create', { namespace });
    }

    _onOpen(detail: { work_item_id?: unknown; mobile?: unknown } | null) {
        if (!detail || typeof detail.work_item_id !== 'string') {
            throw new Error('NetworkleTasksPage: work_item_id required');
        }
        const mobile = detail.mobile === true || isMobileViewport();
        if (mobile) {
            this.navigate('task', { workItemId: detail.work_item_id });
            return;
        }
        this._selectedId = detail.work_item_id;
        void this.updateComplete.then(() => {
            // The originating row can disappear when the workspace narrows.
            this.renderRoot.querySelector<HTMLElement>('.panel')?.focus({ preventScroll: true });
        });
    }

    private changeView(mode: 'list' | 'board') {
        if (!this.renderRoot.querySelector<HTMLElement>('.main')?.offsetWidth) this._closePanel();
        this._viewMode = mode;
    }

    _closePanel() {
        this._selectedId = '';
    }

    private async dismissPanel() {
        const id = this._selectedId;
        this._closePanel();
        await this.updateComplete;
        const board = this.renderRoot.querySelector<PlatformWorkItemBoard>('platform-work-item-board');
        if (board) board.focusItem(id);
        else focusWorkItemRow(this.renderRoot, id);
    }

    private readonly navigateRelated: ServiceNavigator = target => {
        if (target.kind !== 'networkle_entity') return false;
        this.navigate('entity', { itemId: target.id });
        return true;
    };

    override render(): TemplateResult {
        const routeId = this._routeTaskId.value;
        if (routeId) {
            return html`
                <div class="page">
                    <platform-breadcrumbs></platform-breadcrumbs>
                    <platform-work-item-detail
                        layout="page"
                        work-item-id=${routeId}
                        source="networkle"
                        .navigateRelated=${this.navigateRelated}
                    ></platform-work-item-detail>
                </div>
            `;
        }

        const { items, loading, error } = this._workItems;
        this.changes.observeList(String(this._companyId.value), this._workItems.state, 'work_item_id',
            ['title', 'state', 'priority', 'assignment']);
        const highlights = new Set(items.filter(item => this.changes.has(item.work_item_id)).map(item => item.work_item_id));
        const selectedId = this._selectedId;
        const selectedItem = items.find(item => item.work_item_id === selectedId);
        const showPanel = Boolean(selectedItem);

        return html`
            <div class="page" @keydown=${(event: KeyboardEvent) => {
                if (showPanel && dismissTaskPanel(event)) void this.dismissPanel();
            }}>
                <page-header .title=${this.t('tasks_page.title')}>
                    <platform-button slot="actions" icon="plus"
                        aria-label=${this.t('tasks_page.create')}
                        variant="primary" @click=${() => this._openCreate()}></platform-button>
                    <platform-button slot="actions"
                        icon-only
                        aria-label=${this.t('tasks_page.view_list')}
                        variant=${this._viewMode === 'list' ? 'secondary' : 'ghost'}
                        density="compact"
                        aria-pressed=${this._viewMode === 'list'}
                        @click=${() => this.changeView('list')}
                    >
                        <platform-icon name="list" size="16"></platform-icon>
                    </platform-button>
                    <platform-button slot="actions"
                        icon-only
                        aria-label=${this.t('tasks_page.view_board')}
                        variant=${this._viewMode === 'board' ? 'secondary' : 'ghost'}
                        density="compact"
                        aria-pressed=${this._viewMode === 'board'}
                        @click=${() => this.changeView('board')}
                    >
                        <platform-icon name="layers" size="16"></platform-icon>
                    </platform-button>
                </page-header>

                ${items.length === 0 || (!showPanel && (loading || error !== null))
                        ? renderEmptyWorkItems(this, this._workItems, this.t('tasks_page.empty'), () => this._reload())
                        : html`
                            <div class="workspace">
                                <div class="main">
                                    ${this._viewMode === 'board'
                                        ? html`
                                            <platform-work-item-board
                                                .items=${items}
                                                .highlights=${highlights}
                                                selected-work-item-id=${selectedId}
                                                @work-item-open=${(e: CustomEvent) => this._onOpen(e.detail)}
                                                @work-item-changed=${() => this._reload()}
                                            ></platform-work-item-board>
                                          `
                                        : html`
                                            <div class="list">
                                                ${items.map(
                                                    (item) => html`
                                                        <platform-work-item-row
                                                            data-no-default-nav
                                                            .item=${item}
                                                            ?changed=${highlights.has(item.work_item_id)}
                                                            ?selected=${item.work_item_id === selectedId}
                                                            @work-item-open=${(e: CustomEvent) => this._onOpen(e.detail)}
                                                        ></platform-work-item-row>
                                                    `,
                                                )}
                                            </div>
                                          `}
                                </div>
                                ${showPanel
                                    ? html`
                                        <aside class="panel" tabindex="-1" aria-label=${this.t('work_item.detail_title', null, 'platform')}>
                                            <platform-work-item-detail
                                                layout="panel"
                                                work-item-id=${selectedId}
                                                .item=${selectedItem}
                                                source="networkle"
                                                .navigateRelated=${this.navigateRelated}
                                                @close-requested=${this.dismissPanel}
                                                @work-item-changed=${() => this._reload()}
                                            ></platform-work-item-detail>
                                        </aside>
                                      `
                                    : nothing}
                            </div>
                          `}
            </div>
        `;
    }
}

customElements.define('networkle-tasks-page', NetworkleTasksPage);
