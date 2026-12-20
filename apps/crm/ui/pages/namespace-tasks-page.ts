import { progressStyles, renderProgress } from '@platform/lib/components/progress.js';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';
/**
 * CRMNamespaceTasksPage — журнал системных TaskIQ-задач выбранного пространства.
 *
 * Источник данных:
 *  - useResource('crm/tasks', { autoload: false }) — список задач (OffsetPage).
 *    Запрашиваем вручную через `_loadTasks()` после получения namespace,
 *    потому что backend требует параметр `namespace`.
 *
 * Управление задачами (createAsyncOp):
 *  - crm/task_cancel           — POST /tasks/{id}/cancel        (для pending/running)
 *  - crm/task_retry            — POST /tasks/{id}/retry         (для failed/cancelled)
 *  - crm/task_rollback         — POST /tasks/{id}/rollback      (только knowledge_import)
 *  - crm/task_review_complete  — POST /tasks/{id}/review-complete (status=review_required)
 *
 * Live-обновление: доменное событие ``crm/task/updated`` мержится в slice
 * ``crm/tasks`` (воркеры ``note_analyze`` / ``knowledge_import``). После разрыва
 * WS выполняется однократный resync при активных задачах. Дополнительно
 * ``crm/daily_summary/updated`` и смена namespace инициируют перезагрузку списка.
 *
 * Wizard knowledge-import живёт отдельной модалкой `crm.knowledge_import`
 * (PlatformModal). Открывается кнопкой в toolbar страницы (только при
 * выбранном конкретном namespace).
 */

import { html, css } from 'lit';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { CRMNamespacePage } from './crm-namespace-page.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import { platformConfirm } from '@platform/lib/components/platform-confirm-modal.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/fields/platform-field.js';
import { renderEmptyCollection } from '@platform/lib/components/platform-empty-state.js';
import '@platform/lib/components/platform-button.js';
import type {
    CSSResultGroup,
    PropertyDeclarations,
    TemplateResult,
} from 'lit';
import type {
    OpController,
    ResourceController,
} from '@platform/lib/base/use-resource.js';

const TASK_TYPE_FILTERS = Object.freeze([
    Object.freeze({ id: '', labelKey: 'namespace_tasks_page.filter_all' }),
    Object.freeze({ id: 'knowledge_import', labelKey: 'namespace_tasks_page.filter_knowledge_import' }),
    Object.freeze({ id: 'note_analyze', labelKey: 'namespace_tasks_page.filter_note_analyze' }),
    Object.freeze({
        id: 'note_analysis_draft_repair',
        labelKey: 'namespace_tasks_page.filter_note_analysis_draft_repair',
    }),
    Object.freeze({ id: 'note_markdown_format', labelKey: 'namespace_tasks_page.filter_note_markdown_format' }),
    Object.freeze({ id: 'daily_summary', labelKey: 'namespace_tasks_page.filter_daily_summary' }),
    Object.freeze({ id: 'period_summary', labelKey: 'namespace_tasks_page.filter_period_summary' }),
    Object.freeze({
        id: 'namespace_integration_job',
        labelKey: 'namespace_tasks_page.filter_namespace_integration_job',
    }),
    Object.freeze({
        id: 'namespace_suggests_tick',
        labelKey: 'namespace_tasks_page.filter_namespace_suggests_tick',
    }),
    Object.freeze({
        id: 'scheduled_namespace_integration_sync',
        labelKey: 'namespace_tasks_page.filter_scheduled_namespace_integration_sync',
    }),
    Object.freeze({
        id: 'reconcile_daily_summary_tick',
        labelKey: 'namespace_tasks_page.filter_reconcile_daily_summary_tick',
    }),
    Object.freeze({
        id: 'reembed_stale_documents_tick',
        labelKey: 'namespace_tasks_page.filter_reembed_stale_documents_tick',
    }),
]);

const ACTIVE_STATUSES = new Set(['pending', 'running']);

const TYPE_LABEL_KEYS = Object.freeze({
    knowledge_import: 'namespace_tasks_page.type_knowledge_import',
    note_analyze: 'namespace_tasks_page.type_note_analyze',
    note_analysis_draft_repair: 'namespace_tasks_page.type_note_analysis_draft_repair',
    note_markdown_format: 'namespace_tasks_page.type_note_markdown_format',
    daily_summary: 'namespace_tasks_page.type_daily_summary',
    period_summary: 'namespace_tasks_page.type_period_summary',
    namespace_suggests_tick: 'namespace_tasks_page.type_namespace_suggests_tick',
    scheduled_namespace_integration_sync:
        'namespace_tasks_page.type_scheduled_namespace_integration_sync',
    reconcile_daily_summary_tick: 'namespace_tasks_page.type_reconcile_daily_summary_tick',
    reembed_stale_documents_tick: 'namespace_tasks_page.type_reembed_stale_documents_tick',
});

const STATUS_LABEL_KEYS = Object.freeze({
    pending: 'namespace_tasks_page.status_pending',
    running: 'namespace_tasks_page.status_running',
    completed: 'namespace_tasks_page.status_completed',
    failed: 'namespace_tasks_page.status_failed',
    cancelled: 'namespace_tasks_page.status_cancelled',
    review_required: 'namespace_tasks_page.status_review_required',
});

function hasOwnKey<T extends object>(catalog: T, key: string): key is Extract<keyof T, string> {
    return Object.prototype.hasOwnProperty.call(catalog, key);
}

function statusVariant(status: unknown): string {
    switch (status) {
        case 'completed':
            return 'ok';
        case 'failed':
            return 'error';
        case 'cancelled':
            return 'muted';
        case 'review_required':
            return 'warn';
        case 'running':
            return 'progress';
        case 'pending':
        default:
            return 'pending';
    }
}

function formatDateTime(value: unknown): string {
    if (typeof value !== 'string' || value.length === 0) {
        return '—';
    }
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
        return value;
    }
    return date.toLocaleString();
}

export class CRMNamespaceTasksPage extends CRMNamespacePage {
    static i18nNamespace = 'crm';

    static override properties: PropertyDeclarations = {
        _typeFilter: { state: true },
    };
    declare _typeFilter: string;

    static override styles: CSSResultGroup = [
        CRMNamespacePage.styles,
        responsiveTableStyles,
        progressStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                width: 100%;
                height: 100%;
                min-height: 0;
                overflow: hidden;
            }

            .scroll {
                flex: 1;
                min-height: 0;
                overflow-y: auto;
                overflow-x: hidden;
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }

            .panel {
                container-type: inline-size;
                min-width: 0;
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-xl);
                padding: min(var(--island-page-inset), var(--space-4));
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }

            .filters {
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: var(--space-3);
                color: var(--text-secondary);
                font-size: var(--text-sm);
                overflow-wrap: anywhere;
            }

            .filters platform-field {
                width: min(100%, 22rem);
                min-width: 0;
            }

            .mono {
                font-family: var(--font-mono);
                font-size: var(--text-xs);
            }

            .status {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                padding: 2px var(--space-2);
                border-radius: var(--radius-full);
                border: 1px solid var(--glass-border-subtle);
                background: var(--glass-solid-subtle);
                color: var(--text-secondary);
                white-space: nowrap;
            }

            .status.ok       { border-color: var(--success-border); color: var(--success); background: var(--success-bg); }
            .status.error    { border-color: var(--error-border);   color: var(--error);   background: var(--error-bg); }
            .status.warn     { border-color: var(--warning-border); color: var(--warning); background: var(--warning-bg); }
            .status.muted    { color: var(--text-tertiary); }
            .status.progress { border-color: var(--info-border);    color: var(--text-blue);    background: var(--info-bg); }
            .status.pending  { border-color: var(--glass-border-strong); color: var(--text-secondary); background: var(--glass-solid-medium); }

            .stage {
                color: var(--text-tertiary);
                font-size: var(--text-xs);
                margin-top: 4px;
            }

            .actions {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-1);
                justify-content: flex-end;
            }

            .err {
                margin-top: var(--space-2);
                font-size: var(--text-sm);
                color: var(--text-secondary);
                overflow-wrap: anywhere;
            }

            .err summary {
                cursor: pointer;
                color: var(--text-primary);
                font-weight: var(--font-medium);
                padding-block: var(--space-1);
            }

            .err div {
                max-height: 12rem;
                overflow: auto;
                white-space: pre-wrap;
            }
        `,
    ];

    private _tasks: ResourceController;
    private _cancelOp: OpController;
    private _retryOp: OpController;
    private _rollbackOp: OpController;
    private _reviewCompleteOp: OpController;

    constructor() {
        super();
        this._typeFilter = '';

        this._tasks = this.useResource('crm/tasks');
        this._cancelOp = this.useOp('crm/task_cancel');
        this._retryOp = this.useOp('crm/task_retry');
        this._rollbackOp = this.useOp('crm/task_rollback');
        this._reviewCompleteOp = this.useOp('crm/task_review_complete');
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useEvent(CoreEvents.UI_NAMESPACE_CHANGED, () => this._loadTasks());
        this._loadTasks();
    }

    _currentNamespace() {
        return this._crmNamespaceSel.value;
    }

    _loadTasks() {
        const namespace = this._currentNamespace();
        const payload: Record<string, unknown> = { limit: 100, offset: 0 };
        if (typeof namespace === 'string' && namespace.length > 0) {
            payload.namespace = namespace;
        }
        if (this._typeFilter.length > 0) {
            payload.task_type = this._typeFilter;
        }
        this._tasks.load(payload);
    }

    _setTypeFilter(typeId: unknown) {
        if (typeof typeId !== 'string') {
            throw new Error('CRMNamespaceTasksPage._setTypeFilter: typeId required (string)');
        }
        this._typeFilter = typeId;
        this._loadTasks();
    }

    async _onCancel(task: { task_id?: unknown } | null) {
        if (!task || typeof task.task_id !== 'string') {
            throw new Error('_onCancel: task.task_id required');
        }
        const confirmed = await platformConfirm(
            this.t('namespace_tasks_page.confirm_cancel_msg', { task_id: task.task_id }),
            {
                title: this.t('namespace_tasks_page.confirm_cancel_title'),
                variant: 'warning',
                confirmText: this.t('namespace_tasks_page.confirm_cancel_ok'),
                cancelText: this.t('namespace_tasks_page.btn_back'),
            },
        );
        if (!confirmed) {
            return;
        }
        this._cancelOp.run({ task_id: task.task_id });
    }

    _onRetry(task: { task_id?: unknown } | null) {
        if (!task || typeof task.task_id !== 'string') {
            throw new Error('_onRetry: task.task_id required');
        }
        this._retryOp.run({ task_id: task.task_id });
    }

    async _onRollback(task: { task_id?: unknown } | null) {
        if (!task || typeof task.task_id !== 'string') {
            throw new Error('_onRollback: task.task_id required');
        }
        const confirmed = await platformConfirm(
            this.t('namespace_tasks_page.confirm_rollback_msg', { task_id: task.task_id }),
            {
                title: this.t('namespace_tasks_page.confirm_rollback_title'),
                variant: 'danger',
                confirmText: this.t('namespace_tasks_page.confirm_rollback_ok'),
                cancelText: this.t('namespace_tasks_page.btn_back'),
            },
        );
        if (!confirmed) {
            return;
        }
        this._rollbackOp.run({ task_id: task.task_id });
    }

    _onReviewComplete(task: { task_id?: unknown } | null) {
        if (!task || typeof task.task_id !== 'string') {
            throw new Error('_onReviewComplete: task.task_id required');
        }
        this._reviewCompleteOp.run({ task_id: task.task_id });
    }

    _typeLabel(task: unknown): string {
        if (!isPlainRecord(task)) {
            return this.t('namespace_tasks_page.type_unknown');
        }
        const taskType = task.task_type;
        if (typeof taskType !== 'string' || taskType.length === 0) {
            return this.t('namespace_tasks_page.type_unknown');
        }
        if (taskType === 'namespace_integration_job') {
            const data = task.payload;
            if (!isPlainRecord(data)) {
                return this.t('namespace_tasks_page.type_unknown');
            }
            const job = data.job;
            const providerId = data.provider_id;
            const pid = typeof providerId === 'string' ? providerId : '';
            if (job === 'custom_fields') {
                return this.t('namespace_tasks_page.type_integration_custom_fields', {
                    provider_id: pid,
                });
            }
            return this.t('namespace_tasks_page.type_integration_entities', { provider_id: pid });
        }
        if (!hasOwnKey(TYPE_LABEL_KEYS, taskType)) {
            return taskType;
        }
        return this.t(TYPE_LABEL_KEYS[taskType]);
    }

    _statusLabel(status: unknown): string {
        if (typeof status !== 'string' || status.length === 0) {
            return this.t('namespace_tasks_page.status_unknown');
        }
        if (!hasOwnKey(STATUS_LABEL_KEYS, status)) {
            return status;
        }
        return this.t(STATUS_LABEL_KEYS[status]);
    }

    _isAnyOpBusy() {
        return (
            this._cancelOp.busy
            || this._retryOp.busy
            || this._rollbackOp.busy
            || this._reviewCompleteOp.busy
        );
    }

    override render(): TemplateResult {
        const namespace = this._currentNamespace();
        const tasks = this._tasks.items;
        const loading = this._tasks.loading;
        return html`
            <page-header
                title=${this.t('namespace_tasks_page.title')}
                subtitle=${this.t('namespace_tasks_page.subtitle')}
            >
                ${namespace !== null ? html`
                    <platform-button slot="actions" icon="upload"
                        aria-label=${this.t('namespace_tasks_page.action_import')}
                        density="compact" @click=${() => this.openModal('crm.knowledge_import')}></platform-button>
                ` : ''}
                <platform-button slot="actions" icon="refresh"
                    aria-label=${this.t('namespace_tasks_page.refresh')}
                    density="compact" variant="secondary" ?loading=${loading} @click=${() => this._loadTasks()}></platform-button>
            </page-header>
            <div class="scroll">
                ${this._renderTasksPanel(tasks, namespace)}
            </div>
        `;
    }

    _renderTasksPanel(tasks: readonly Record<string, unknown>[], namespace: string | null | undefined): TemplateResult {
        return html`
            <div class="panel">
                <div class="filters">
                    <platform-field type="enum" mode="edit"
                        aria-label=${this.t('namespace_tasks_page.col_type')}
                        .value=${this._typeFilter}
                        .config=${{ values: TASK_TYPE_FILTERS.map(({ id, labelKey }) => ({
                            value: id, label: this.t(labelKey),
                        })) }}
                        @change=${(event: CustomEvent<{ value: string }>) => this._setTypeFilter(event.detail.value)}
                    ></platform-field>
                    ${namespace == null
                        ? this.t('namespace_tasks_page.namespace_label_all')
                        : this.t('namespace_tasks_page.namespace_label', { namespace })}
                </div>
                ${tasks.length > 0
                    ? this._renderTable(tasks)
                    : renderEmptyCollection(this._tasks, {
                        icon: 'checklist',
                        empty: this.t('namespace_tasks_page.empty'),
                        loading: this.t('namespace_tasks_page.loading'),
                        failed: this.t('namespace_tasks_page.load_failed'),
                        retry: this.t('namespace_tasks_page.refresh'),
                    }, () => this._loadTasks())}
            </div>
        `;
    }

    _renderTable(tasks: readonly Record<string, unknown>[]): TemplateResult {
        return html`
            <div class="records-table-scroll">
                <table class="records-table">
                    <thead>
                        <tr>
                            <th>${this.t('namespace_tasks_page.col_created')}</th>
                            <th>${this.t('namespace_tasks_page.col_type')}</th>
                            <th>${this.t('namespace_tasks_page.col_status')}</th>
                            <th>${this.t('namespace_tasks_page.col_progress')}</th>
                            <th style="text-align:right;">${this.t('namespace_tasks_page.col_actions')}</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${tasks.map((task) => this._renderRow(task))}
                    </tbody>
                </table>
            </div>
        `;
    }

    _renderRow(task: Record<string, unknown>): TemplateResult {
        const variant = statusVariant(task.status);
        const status = typeof task.status === 'string' ? task.status : '';
        const stage = task.stage && task.stage !== status ? task.stage : null;
        const pct = typeof task.progress_pct === 'number' ? task.progress_pct : 0;
        const showCancel = ACTIVE_STATUSES.has(status);
        const showRetry = status === 'failed' || status === 'cancelled';
        const showRollback = task.task_type === 'knowledge_import' && status === 'completed';
        const showReviewComplete = task.task_type === 'knowledge_import' && status === 'review_required';
        const opBusy = this._isAnyOpBusy();
        return html`
            <tr>
                <td class="mono" data-label=${this.t('namespace_tasks_page.col_created')}>${formatDateTime(task.created_at)}</td>
                <td data-label=${this.t('namespace_tasks_page.col_type')}>
                    <div>
                        <div>${this._typeLabel(task)}</div>
                        <div class="mono" style="color: var(--text-tertiary);">${task.task_id}</div>
                    </div>
                </td>
                <td data-label=${this.t('namespace_tasks_page.col_status')}>
                    <div>
                        <span class="status ${variant}">
                            ${this._statusLabel(task.status)}
                        </span>
                        ${task.cancel_requested
                            ? html`<div class="stage">${this.t('namespace_tasks_page.cancel_requested')}</div>`
                            : ''}
                        ${task.error_message
                            ? html`<details class="err">
                                <summary>${this.t('namespace_tasks_page.error_details')}</summary>
                                <div>${task.error_message}</div>
                            </details>`
                            : ''}
                    </div>
                </td>
                <td data-label=${this.t('namespace_tasks_page.col_progress')}>
                    <div>
                        ${renderProgress(this.t('namespace_tasks_page.col_progress'), pct)}
                        <div class="stage">
                            ${pct}%${stage ? html` · ${stage}` : ''}
                        </div>
                    </div>
                </td>
                <td class="record-controls">
                    <div class="actions">
                        ${showCancel ? html`
                            <platform-button density="compact" ghost danger
                                ?disabled=${opBusy}
                                @click=${() => this._onCancel(task)}
                            >
                                <platform-icon name="close" size="12"></platform-icon>
                                ${this.t('namespace_tasks_page.action_cancel')}
                            </platform-button>
                        ` : ''}
                        ${showRetry ? html`
                            <platform-button density="compact" variant="secondary"
                                ?disabled=${opBusy}
                                @click=${() => this._onRetry(task)}
                            >
                                <platform-icon name="refresh" size="12"></platform-icon>
                                ${this.t('namespace_tasks_page.action_retry')}
                            </platform-button>
                        ` : ''}
                        ${showReviewComplete ? html`
                            <platform-button density="compact" variant="secondary"
                                ?disabled=${opBusy}
                                @click=${() => this._onReviewComplete(task)}
                            >
                                <platform-icon name="check" size="12"></platform-icon>
                                ${this.t('namespace_tasks_page.action_review_complete')}
                            </platform-button>
                        ` : ''}
                        ${showRollback ? html`
                            <platform-button density="compact" ghost danger
                                ?disabled=${opBusy}
                                @click=${() => this._onRollback(task)}
                            >
                                <platform-icon name="rotate-ccw" size="12"></platform-icon>
                                ${this.t('namespace_tasks_page.action_rollback')}
                            </platform-button>
                        ` : ''}
                    </div>
                </td>
            </tr>
        `;
    }
}

customElements.define('crm-namespace-tasks-page', CRMNamespaceTasksPage);
