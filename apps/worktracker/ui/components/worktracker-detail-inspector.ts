/**
 * WorktrackerDetailInspector — sticky properties sidebar.
 */

import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { changeHighlight } from '@platform/lib/platform-element/change-highlight.js';
import { changedValue } from '@platform/lib/styles/shared/records.styles.js';
import { formatPlatformDateTime } from '@platform/lib/utils/format-platform-date.js';
import { worktrackerInspectorStyles } from '../styles/worktracker-inspector.styles.js';
import { workItemAssigneeUserId } from '@platform/lib/utils/work-item-display.js';
import { workItemStateStyles } from '@platform/lib/styles/shared/work-item-state.styles.js';
import type { WorkItemLike } from '../_helpers/work-item-detail-shared.js';
import './worktracker-inspector-row.js';
import './worktracker-priority-picker.js';
import './worktracker-assignee-picker.js';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/fields/platform-field.js';
import '@platform/lib/components/platform-variables-panel.js';

export class WorktrackerDetailInspector extends PlatformElement {
    static i18nNamespace = 'worktracker';
    declare item: WorkItemLike | null;
    declare dueDateDraft: string;
    declare labelsDraft: unknown[];
    declare variablesDraft: Record<string, unknown>;
    declare statusValue: string;
    declare statusConfig: Record<string, unknown>;
    declare priorityConfig: Record<string, unknown>;
    declare teamOptions: unknown[];
    declare queueLabel: string;
    declare boardLabel: string;
    declare locale: string;
    declare showTitle: boolean;
    declare showLifecycleActions: boolean;
    declare showComplete: boolean;
    declare showClaim: boolean;


    static override properties = {
        item: { attribute: false },
        dueDateDraft: { type: String, attribute: 'due-date-draft' },
        labelsDraft: { type: Array, attribute: false },
        variablesDraft: { type: Object, attribute: false },
        statusValue: { type: String, attribute: 'status-value' },
        statusConfig: { type: Object, attribute: false },
        priorityConfig: { type: Object, attribute: false },
        teamOptions: { type: Array, attribute: false },
        queueLabel: { type: String, attribute: 'queue-label' },
        boardLabel: { type: String, attribute: 'board-label' },
        locale: { type: String },
        showTitle: { type: Boolean, attribute: 'show-title' },
        showLifecycleActions: { type: Boolean, attribute: 'show-lifecycle-actions' },
        showComplete: { type: Boolean, attribute: 'show-complete' },
        showClaim: { type: Boolean, attribute: 'show-claim' },
    };

    static override styles = [
        PlatformElement.styles,
        worktrackerInspectorStyles,
        workItemStateStyles,
        css`
            [data-remote-change] { ${changedValue} }
            :host {
                display: block;
                min-width: 0;
            }
        `,
    ];

    constructor() {
        super();
        this.item = null;
        this.dueDateDraft = '';
        this.labelsDraft = [];
        this.variablesDraft = {};
        this.statusValue = '';
        this.statusConfig = {};
        this.priorityConfig = {};
        this.teamOptions = [];
        this.queueLabel = '';
        this.boardLabel = '';
        this.locale = 'ru';
        this.showTitle = true;
        this.showLifecycleActions = false;
        this.showComplete = true;
        this.showClaim = false;
    }

    private _formatTimestamp(value: unknown) {
        if (typeof value !== 'string' || value.length === 0) {
            return '';
        }
        return formatPlatformDateTime(value, this.locale);
    }

    private _renderToolbar() {
        if (!this.showLifecycleActions && !this.showClaim) {
            return nothing;
        }
        return html`
            <div class="wt-inspector-toolbar">
                ${this.showClaim ? html`
                    <platform-button toolbar density="compact" variant="ghost"
                        icon="user-plus"
                        aria-label=${this.t('detail_panel.claim')}
                        @click=${() => this.emit('wt-claim', null)}
                    ></platform-button>
                ` : nothing}
                ${this.showLifecycleActions ? html`
                    ${this.showComplete ? html`
                    <platform-button toolbar density="compact" variant="ghost"
                        icon="check"
                        aria-label=${this.t('detail_panel.complete')}
                        @click=${() => this.emit('wt-complete', null)}
                    ></platform-button>
                    ` : nothing}
                    <platform-button toolbar density="compact" variant="ghost"
                        icon="close"
                        aria-label=${this.t('detail_panel.cancel')}
                        @click=${() => this.emit('wt-cancel', null)}
                    ></platform-button>
                ` : nothing}
            </div>
        `;
    }

    override render() {
        const item = this.item;
        if (!item) {
            return nothing;
        }

        const key = typeof item.work_item_id === 'string' ? item.work_item_id : undefined;
        const assigneeId = workItemAssigneeUserId(item);
        const queue = typeof this.queueLabel === 'string' ? this.queueLabel : '';
        const board = typeof this.boardLabel === 'string' ? this.boardLabel : '';

        const secondary = html`
            <worktracker-priority-picker
                .value=${item.priority}
                .config=${this.priorityConfig}
                @wt-priority-change=${(e: CustomEvent<{ value?: unknown }>) => {
                    const value = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                    this.emit('wt-priority-change', { value });
                }}
            ></worktracker-priority-picker>
            <worktracker-inspector-row label=${this.t('detail_page.label_labels')}>
                <platform-field
                    type="array"
                    mode="edit"
                    pill-density="dense"
                    pill-embed
                    .label=${''}
                    .value=${this.labelsDraft}
                    @change=${(e: CustomEvent<{ value?: unknown }>) => {
                        const values = e.detail && Array.isArray(e.detail.value) ? e.detail.value : [];
                        this.emit('wt-labels-change', { values });
                    }}
                ></platform-field>
            </worktracker-inspector-row>
            <div class="wt-inspector-section">
                <platform-variables-panel
                    section-title=${this.t('detail_page.section_variables')}
                    .variables=${this.variablesDraft}
                    @variables-change=${(e: CustomEvent<{ variables?: unknown }>) => {
                        const variables = e.detail && e.detail.variables && typeof e.detail.variables === 'object'
                            ? e.detail.variables
                            : {};
                        this.emit('wt-variables-change', { variables });
                    }}
                ></platform-variables-panel>
            </div>
            <div class="wt-inspector-meta">
                ${board.length > 0 ? html`
                    <worktracker-inspector-row label=${this.t('detail_page.label_board')}>
                        <button type="button" class="wt-inspector-link" @click=${() => this.emit('wt-board-open', null)}>
                            ${board}
                        </button>
                    </worktracker-inspector-row>
                ` : nothing}
                <worktracker-inspector-row label=${this.t('detail_page.label_kind')}>
                    <span class="wt-inspector-readonly">${this.t('kind.' + item.kind)}</span>
                </worktracker-inspector-row>
                <worktracker-inspector-row label=${this.t('detail_page.label_created')}>
                    <span class="wt-inspector-readonly">${this._formatTimestamp(item.created_at)}</span>
                </worktracker-inspector-row>
                <worktracker-inspector-row label=${this.t('detail_page.label_updated')}>
                    <span class="wt-inspector-readonly">${this._formatTimestamp(item.updated_at)}</span>
                </worktracker-inspector-row>
            </div>
        `;

        return html`
            <aside class="wt-inspector">
                ${this.showTitle ? html`
                    <h3 class="wt-inspector-title">${this.t('detail_page.section_properties')}</h3>
                ` : nothing}
                <worktracker-inspector-row label=${this.t('detail_page.label_state')}>
                    <platform-field
                        aria-label=${this.t('detail_page.label_state')}
                        class="status-control" type="enum"
                        ?data-remote-change=${changeHighlight(key, this.statusValue)}
                        mode="edit"
                        pill-density="dense"
                        pill-embed
                        .label=${''}
                        .value=${this.statusValue}
                        .config=${this.statusConfig}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            const value = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                            this.emit('wt-status-change', { value });
                        }}
                    >
                        <span slot="prefix" class="state-dot" data-state=${item.state} aria-hidden="true"></span>
                    </platform-field>
                </worktracker-inspector-row>
                <worktracker-inspector-row label=${this.t('detail_page.label_due_date')}>
                    <platform-field
                        type="datetime" .placeholder=${this.t('my_page.unscheduled')}
                        aria-label=${this.t('detail_page.label_due_date')}
                        mode="edit"
                        pill-density="dense"
                        pill-embed
                        .label=${''}
                        .value=${this.dueDateDraft}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            const value = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                            this.emit('wt-due-date-change', { value });
                        }}
                    ></platform-field>
                </worktracker-inspector-row>
                <worktracker-assignee-picker
                    ?data-remote-change=${changeHighlight(key, JSON.stringify([item.assignment?.work_queue_id, assigneeId]))}
                    user-id=${assigneeId}
                    queue-label=${queue}
                    .teamOptions=${this.teamOptions}
                    @wt-assignee-change=${(e: CustomEvent<{ user_id?: unknown }>) => {
                        const userId = e.detail && typeof e.detail.user_id === 'string' ? e.detail.user_id : '';
                        this.emit('wt-assignee-change', { user_id: userId });
                    }}
                ></worktracker-assignee-picker>
                ${this.hasAttribute('inline') ? html`
                    <details>
                        <summary>${this.t('detail_page.more_properties')}</summary>
                        ${secondary}
                    </details>
                ` : secondary}
                ${this._renderToolbar()}
            </aside>
        `;
    }
}

customElements.define('worktracker-detail-inspector', WorktrackerDetailInspector);
