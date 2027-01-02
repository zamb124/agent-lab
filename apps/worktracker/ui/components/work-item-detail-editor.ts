/**
 * WorkItemDetailEditor — orchestrator for task detail (panel / page / inspector-only).
 */

import { isOwnQuestion, isSupportQuestion, isTerminalWorkItemState, responseVersion } from '@platform/lib/utils/work-item-state.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';
import { before } from '@platform/lib/utils/instant.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { TEAM_EVENTS } from '@platform/lib/events/index.js';
import {
    WORK_ITEM_EVENTS,
    WORK_ITEM_MUTATION_SUCCEEDED,
    requireWorkItemMoveRecords,
} from '@platform/lib/events/resources/work-items.resource.js';
import {
    WORK_ITEM_STATES,
    WORK_ITEM_PRIORITIES,
    assigneeIsQueue,
    canChangeWorkItem,
    canClaimWorkItem,
    workItemFromEventPayload,
    workItemAllowsSilentComplete,
} from '../_helpers/work-item-detail-shared.js';
import { buttonStyles } from '@platform/lib/styles/shared/button.styles.js';
import { worktrackerDetailEditorLayoutStyles } from '../styles/worktracker-detail-editor-layout.styles.js';
import { worktrackerSurfacesStyles } from '../styles/worktracker-surfaces.styles.js';
import './worktracker-detail-content.js';
import '@platform/lib/components/worktracker-activity-thread.js';
import './worktracker-detail-inspector.js';
import '@platform/lib/components/platform-icon.js';
import '@platform/lib/components/fields/platform-field.js';
import { PlatformFlowUI } from '@platform/lib/flow-ui/components/platform-flow-ui.js';
import '@platform/lib/components/platform-spinner.js';
import '@platform/lib/components/platform-empty-state.js';
import type { CSSResultGroup, PropertyValues } from 'lit';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';
import type { OpController, ResourceController } from '@platform/lib/base/use-resource.js';
import type { WorkItemLike } from '../_helpers/work-item-detail-shared.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

interface TeamMemberLike {
    user_id?: unknown;
    name?: unknown;
    [key: string]: unknown;
}

interface WorkItemRecord extends WorkItemLike {
    work_item_id: string;
}

function workItemRecord(value: unknown): WorkItemRecord | null {
    if (!isPlainRecord(value)) return null;
    const workItemId = value.work_item_id;
    if (typeof workItemId !== 'string' || workItemId.length === 0) return null;
    const record: WorkItemRecord = { work_item_id: workItemId };
    for (const [key, field] of Object.entries(value)) record[key] = field;
    record.work_item_id = workItemId;
    return record;
}

export class WorkItemDetailEditor extends PlatformElement {
    static i18nNamespace = 'worktracker';
    declare workItemId: string;
    declare layout: string;
    declare active: boolean;
    declare _titleDraft: string;
    private lastItem: WorkItemRecord | null = null;
    declare _previousTitle: string | null;
    declare _restoringTitle: boolean;
    declare _updatedDescription: boolean;
    declare _descriptionDraft: string;
    declare _labelsDraft: unknown[];
    declare _dueDateDraft: string;
    declare _attachmentsDraft: Record<string, unknown>[];
    declare _variablesDraft: Record<string, unknown>;
    declare _savingTitle: boolean;
    declare _savingDescription: boolean;
    declare hideInspector: boolean;
    declare _readyToFinish: string | null;
    private _workItems: ResourceController;
    private _boards: ResourceController;
    private _queues: ResourceController;
    private readonly viewer = this.select(state => state.auth.user?.user_id);
    private _claimOp: OpController;
    private _completeOp: OpController;
    private _cancelOp: OpController;
    private _moveOp: OpController;
    private _assignOp: OpController;
    private _localeSel: SelectController<unknown>;
    private _teamSel: SelectController<TeamMemberLike[] | undefined>;
    private _teamLoadingSel: SelectController<boolean | undefined>;


    static override properties = {
        workItemId: { type: String, attribute: 'work-item-id' },
        layout: { type: String },
        active: { type: Boolean },
        _titleDraft: { state: true },
        _previousTitle: { state: true },
        _restoringTitle: { state: true },
        _updatedDescription: { state: true },
        _descriptionDraft: { state: true },
        _labelsDraft: { state: true },
        _dueDateDraft: { state: true },
        _attachmentsDraft: { state: true },
        _variablesDraft: { state: true },
        _savingTitle: { state: true },
        _savingDescription: { state: true },
        _readyToFinish: { state: true },
        hideInspector: { type: Boolean, attribute: false },
    };

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        buttonStyles,
        worktrackerSurfacesStyles,
        worktrackerDetailEditorLayoutStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                min-width: 0;
                flex: 1;
            }
            :host([layout="panel"]) {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
            }
            :host([layout="inspector-only"]) {
                display: block;
            }
            :host([layout="inspector-only"]) worktracker-detail-inspector {
                width: 100%;
            }
            .wt-page-main,
            .wt-panel-stack {
                min-width: 0;
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
                height: auto;
            }
            .wt-page-main worktracker-detail-content,
            .wt-page-main worktracker-activity-thread {
                flex: 0 0 auto;
                width: 100%;
            }
            .wt-detail-card {
                display: flex;
                flex-direction: column;
                width: 100%;
                height: auto;
                box-sizing: border-box;
            }
            .wt-inspector-card {
                width: 100%;
                box-sizing: border-box;
                padding: var(--worktracker-surface-padding);
            }
            :host([layout="panel"]) .wt-inspector-sticky { position: static; }
            :host([layout="panel"]) .wt-inspector-card {
                background: transparent;
                border: none;
                padding: var(--space-2) 0;
                box-shadow: none;
            }
            .move-error {
                margin: var(--space-2) 0 0;
                color: var(--error);
                font-size: var(--text-xs);
            }
            .wt-hitl {
                display: flex;
                flex-direction: column;
                gap: var(--space-3);
                min-width: 0;
            }
            .wt-hitl-title {
                margin: 0;
                font-size: var(--text-sm);
                font-weight: 600;
                color: var(--text-secondary);
            }
            .wt-hitl-hint {
                margin: 0;
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                line-height: 1.4;
            }
            .wt-hitl-chat {
                display: flex;
                flex-direction: column;
                min-height: 360px;
                border: 1px solid var(--border-subtle);
                border-radius: var(--radius-lg);
                overflow: hidden;
            }
            /*
             * Conversation shell is height:100% and does not size to content.
             * min-height is not a specified height for % children — page layout
             * is document-flow (height:auto), so the host must set a real height.
             */
            :host([layout="page"]) .wt-hitl-chat {
                height: min(70vh, 40rem);
                min-height: 22rem;
            }
            .wt-hitl-chat platform-flow-ui {
                flex: 1 1 auto;
                align-self: stretch;
                width: 100%;
                min-width: 0;
                min-height: 0;
                height: 100%;
            }
            .wt-hitl-complete {
                display: flex;
                justify-content: flex-end;
            }
        `,
    ];

    constructor() {
        super();
        this.workItemId = '';
        this.layout = 'panel';
        this.active = true;
        this._previousTitle = null;
        this._restoringTitle = false;
        this._updatedDescription = false;
        this._titleDraft = '';
        this._descriptionDraft = '';
        this._labelsDraft = [];
        this._dueDateDraft = '';
        this._attachmentsDraft = [];
        this._variablesDraft = {};
        this._savingTitle = false;
        this._savingDescription = false;
        this.hideInspector = false;
        this._readyToFinish = null;
        this._workItems = this.useResource('worktracker/work_items');
        this._boards = this.useResource('worktracker/boards');
        this._queues = this.useResource('worktracker/work_queues');
        this._claimOp = this.useOp('worktracker/work_item_claim');
        this._completeOp = this.useOp('worktracker/work_item_complete');
        this._cancelOp = this.useOp('worktracker/work_item_cancel');
        this._moveOp = this.useOp('worktracker/work_item_move');
        this._assignOp = this.useOp('worktracker/work_item_assign');
        this._localeSel = this.select((state) => state.i18n.locale);
        this._teamSel = this.select((s) => s.team.members);
        this._teamLoadingSel = this.select((s) => s.team.loading);

        const syncItem = (event: PlatformEvent) => {
            const item = workItemFromEventPayload(event.payload);
            const record = workItemRecord(item);
            if (record === null || record.work_item_id !== this.workItemId) {
                return;
            }
            this._applyItemDrafts(record, event.type === 'worktracker/work_item/updated');
        };

        this.useEvent(this._workItems.resource.events.ITEM_LOADED, syncItem);
        this.useEvent(this._workItems.resource.events.UPDATED, syncItem);
        for (const eventType of WORK_ITEM_MUTATION_SUCCEEDED) {
            this.useEvent(eventType, syncItem);
        }
        for (const eventType of WORK_ITEM_EVENTS) {
            this.useEvent(eventType, syncItem);
        }
        this.useEvent(CoreEvents.AUTH_USER_LOADED, () => {
            if (this.active && this.workItemId) {
                this._load();
            }
        });
    }

    override connectedCallback() {
        super.connectedCallback();
        this._ensureTeamMembers();
    }

    override willUpdate(changed: PropertyValues<this>) {
        super.willUpdate(changed);
        const validLayouts = new Set(['panel', 'page', 'inspector-only']);
        if (!validLayouts.has(this.layout)) {
            throw new Error(`WorkItemDetailEditor: invalid layout "${this.layout}"`);
        }
        if ((changed.has('workItemId') || changed.has('active')) && this.active && this.workItemId) {
            this._load();
        }
        if (changed.has('workItemId')) {
            this.lastItem = null;
            this._previousTitle = null;
            this._restoringTitle = false;
            this._updatedDescription = false;
            const item = this._item();
            if (item) {
                this._applyItemDrafts(item);
            } else {
                this._titleDraft = '';
                this._descriptionDraft = '';
                this._labelsDraft = [];
                this._dueDateDraft = '';
                this._attachmentsDraft = [];
                this._variablesDraft = {};
            }
        }
    }

    private _cloneVariables(raw: unknown): Record<string, unknown> {
        if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
            return {};
        }
        return JSON.parse(JSON.stringify(raw));
    }

    private _cloneFileRefs(raw: unknown): Record<string, unknown>[] {
        if (!Array.isArray(raw)) {
            return [];
        }
        return raw.filter((row): row is Record<string, unknown> => Boolean(row && typeof row === 'object')).map((row) => ({ ...row }));
    }

    private _applyItemDrafts(item: WorkItemRecord, pushed = false) {
        const previous = this.lastItem;
        if (previous && typeof previous.updated_at === 'string' && typeof item.updated_at === 'string'
            && before(item.updated_at, previous.updated_at)) return;
        this.lastItem = item;
        const title = typeof item.title === 'string' ? item.title : '';
        const description = typeof item.description === 'string' ? item.description : '';
        // The user may still be typing while a push or an earlier save resolves.
        if (!previous || this._titleDraft === previous.title) {
            if (title !== this._titleDraft) {
                this._previousTitle = pushed && previous && !this._restoringTitle ? this._titleDraft : null;
            }
            this._titleDraft = title;
        }
        if (!previous || this._descriptionDraft === (previous.description ?? '')) {
            if (description !== this._descriptionDraft) this._updatedDescription = pushed && !!previous;
            this._descriptionDraft = description;
        }
        this._labelsDraft = Array.isArray(item.labels) ? [...item.labels] : [];
        this._dueDateDraft = typeof item.due_date === 'string' ? item.due_date : '';
        this._attachmentsDraft = this._cloneFileRefs(item.attachments);
        this._variablesDraft = this._cloneVariables(item.variables);
        if (typeof item.board_id === 'string' && item.board_id.length > 0) {
            this._boards.get(item.board_id);
        }
        if (assigneeIsQueue(item)) {
            if (!Array.isArray(this._queues.items) || this._queues.items.length === 0) {
                this._queues.load();
            }
        }
    }

    private _ensureTeamMembers() {
        const members = this._teamSel.value;
        const loading = this._teamLoadingSel.value;
        if ((!Array.isArray(members) || members.length === 0) && !loading) {
            this.dispatch(TEAM_EVENTS.MEMBERS_LOAD_REQUESTED, null);
        }
    }

    private _load() {
        if (!this.workItemId) {
            return;
        }
        this._ensureTeamMembers();
        this._workItems.get(this.workItemId);
    }

    private _item(): WorkItemRecord | null {
        if (!this.workItemId) {
            return null;
        }
        const cached = workItemRecord(this._workItems.byId[this.workItemId]);
        if (cached !== null) return cached;
        const fromList = this._workItems.items.find((row) => isPlainRecord(row) && row.work_item_id === this.workItemId);
        return fromList === undefined ? null : workItemRecord(fromList);
    }

    private async _restoreTitle() {
        const item = this._item();
        const title = this._previousTitle;
        if (!item || !title || this._restoringTitle || this._titleDraft !== item.title
            || !canChangeWorkItem(item, this.viewer.value)) return;
        this._restoringTitle = true;
        try {
            const saved = await this._workItems.updateAndWait(item.work_item_id, { title, expected_title: item.title });
            if (item.work_item_id === this.workItemId && !saved) this._workItems.get(item.work_item_id);
        } finally {
            if (item.work_item_id === this.workItemId) this._restoringTitle = false;
        }
    }

    private _saveTitle() {
        const item = this._item();
        if (!item || this._savingTitle) {
            return;
        }
        const nextTitle = this._titleDraft.trim();
        if (!nextTitle || nextTitle === item.title) {
            return;
        }
        this._savingTitle = true;
        this._workItems.update(item.work_item_id, { title: nextTitle });
        this._savingTitle = false;
    }

    private _saveDescription() {
        const item = this._item();
        if (!item || this._savingDescription) {
            return;
        }
        if (this._descriptionDraft === item.description) {
            return;
        }
        this._savingDescription = true;
        this._workItems.update(item.work_item_id, { description: this._descriptionDraft });
        this._savingDescription = false;
    }

    private _saveAttachments(files: unknown) {
        const item = this._item();
        if (!item || !Array.isArray(files)) {
            return;
        }
        this._workItems.update(item.work_item_id, { attachments: files });
    }

    private _saveVariables(variables: unknown) {
        const item = this._item();
        if (item === null || !isPlainRecord(variables)) return;
        const currentVariables = item.variables;
        const currentFingerprint = JSON.stringify(currentVariables === undefined || currentVariables === null ? {} : currentVariables);
        const nextFingerprint = JSON.stringify(variables);
        if (currentFingerprint === nextFingerprint) {
            return;
        }
        this._workItems.update(item.work_item_id, { variables });
    }

    private _savePriority(value: unknown) {
        const item = this._item();
        if (!item || typeof value !== 'string' || value.length === 0 || value === item.priority) {
            return;
        }
        this._workItems.update(item.work_item_id, { priority: value });
    }

    private _saveLabels(values: unknown) {
        const item = this._item();
        if (!item || !Array.isArray(values)) {
            return;
        }
        this._workItems.update(item.work_item_id, { labels: values });
    }

    private _saveDueDate(value: unknown) {
        const item = this._item();
        if (!item) {
            return;
        }
        const normalized = typeof value === 'string' && value.length > 0
            ? value
            : null;
        const current = typeof item.due_date === 'string' ? item.due_date : null;
        if (normalized === current) {
            return;
        }
        this._workItems.update(item.work_item_id, { due_date: normalized });
    }

    private _moveFailureMessage(workItemId: string): string | null {
        const failure = requireWorkItemMoveRecords(this._moveOp.state).moveErrors[workItemId];
        if (failure !== undefined) {
            return failure.message;
        }
        return this._moveOp.error;
    }

    private _saveStatus(value: unknown) {
        const item = this._item();
        if (!item || typeof value !== 'string' || value.length === 0) {
            return;
        }
        if (value === this._status(item).value) return;
        if (typeof item.board_id === 'string' && item.board_id.length > 0) {
            const board = this._boards.byId[item.board_id];
            if (board && Array.isArray(board.columns)) {
                const column = board.columns.find((col) => col && col.board_column_id === value);
                if (column) {
                    this._moveOp.run({
                        work_item_id: item.work_item_id,
                        board_column_id: value,
                    });
                    return;
                }
            }
        }
        this._moveOp.run({
            work_item_id: item.work_item_id,
            state: value,
        });
    }

    private _saveAssignee(userId: unknown) {
        const item = this._item();
        if (!item || typeof userId !== 'string' || userId.length === 0) {
            return;
        }
        this._assignOp.run({
            work_item_id: item.work_item_id,
            assignment: { assignee_kind: 'users', user_ids: [userId] },
        });
    }

    private _claim() {
        if (!this.workItemId) {
            return;
        }
        this._claimOp.run({ work_item_id: this.workItemId });
    }

    private async _complete(): Promise<void> {
        if (!this.workItemId) {
            return;
        }
        await this._completeOp.run({ work_item_id: this.workItemId, ...responseVersion(this._item()?.response), resolution_text: '' });
    }

    private _cancel() {
        if (!this.workItemId) {
            return;
        }
        this._cancelOp.run({ work_item_id: this.workItemId, ...responseVersion(this._item()?.response) });
    }

    private _priorityEnumConfig() {
        return {
            values: WORK_ITEM_PRIORITIES.map((value) => ({
                value,
                label: this.t(`priority.${value}`),
            })),
        };
    }

    private _status(item: WorkItemRecord) {
        const state = typeof item.state === 'string' ? item.state : 'open';
        const board = typeof item.board_id === 'string' ? this._boards.byId[item.board_id] : null;
        if (board && Array.isArray(board.columns) && board.columns.length > 0) {
            const values = board.columns.map(col => ({value: col.board_column_id, label: col.label}));
            const column = board.columns.find(col => col.board_column_id === item.board_column_id);
            if (column && column.state === state) return { value: column.board_column_id, values };
            // A missing or out-of-date lane must never mask the actual task state.
            let value = 'state:' + state;
            while (values.some(option => option.value === value)) value = ':' + value;
            return { value, values: [...values, {value, label: this.t('state.' + state)}] };
        }
        return { value: state, values: WORK_ITEM_STATES.map(value => ({value, label: this.t('state.' + value)})) };
    }

    private _teamMemberOptions() {
        const members = this._teamSel.value;
        if (!Array.isArray(members)) {
            return [];
        }
        const flowBadge = this.t('detail_page.assignee_flow_badge');
        return members
            .filter((member): member is TeamMemberLike => Boolean(member && typeof member.user_id === 'string' && member.user_id.length > 0))
            .map((member) => {
                const userId = member.user_id as string;
                const name = typeof member.name === 'string' && member.name.length > 0
                    ? member.name
                    : userId;
                const label = member.is_flow_employee === true
                    ? `${name} (${flowBadge})`
                    : name;
                return { value: userId, label };
            });
    }

    private _boardLabel(item: WorkItemRecord) {
        if (typeof item.board_id !== 'string' || item.board_id.length === 0) {
            return '';
        }
        const board = this._boards.byId[item.board_id];
        if (!board || typeof board.name !== 'string') {
            return item.board_id;
        }
        return board.name;
    }

    private _queueLabel(item: WorkItemRecord) {
        if (!assigneeIsQueue(item)) {
            return '';
        }
        const queueId = item.assignment?.work_queue_id;
        if (typeof queueId !== 'string' || queueId.length === 0) {
            return '';
        }
        const queue = this._queues.items.find(
            (row) => row && row.work_queue_id === queueId,
        );
        if (queue && typeof queue.name === 'string') {
            return queue.name;
        }
        return queueId;
    }

    private _openBoard(item: WorkItemRecord) {
        if (typeof item.board_id !== 'string' || item.board_id.length === 0) {
            return;
        }
        this.navigate('board', {}, { search: `?board_id=${encodeURIComponent(item.board_id)}` });
    }

    private _resolutionText(item: WorkItemRecord) {
        const resolution = item.resolution;
        if (!isPlainRecord(resolution)) {
            return '';
        }
        return typeof resolution.text === 'string' ? resolution.text : '';
    }

    private _resolutionFiles(item: WorkItemRecord) {
        const resolution = item.resolution;
        if (!isPlainRecord(resolution)) {
            return [];
        }
        return this._cloneFileRefs(resolution.files);
    }

    private _renderInspector(item: WorkItemRecord, showTitle: boolean) {
        const status = this._status(item);
        const showClaim = canClaimWorkItem(item, this.viewer.value);
        const moveFailure = this._moveFailureMessage(item.work_item_id);
        return html`
            <div class="wt-inspector-sticky" slot=${this.layout === 'panel' ? 'properties' : nothing}>
                <div class="wt-card wt-inspector-card">
                    <worktracker-detail-inspector
                    .item=${item}
                    ?inline=${this.layout === 'panel'}
                    due-date-draft=${this._dueDateDraft}
                    .labelsDraft=${this._labelsDraft}
                    .variablesDraft=${this._variablesDraft}
                    status-value=${status.value}
                    .statusConfig=${{values: status.values}}
                    .priorityConfig=${this._priorityEnumConfig()}
                    .teamOptions=${this._teamMemberOptions()}
                    queue-label=${this._queueLabel(item)}
                    board-label=${this._boardLabel(item)}
                    locale=${this._localeSel.value}
                    .showTitle=${showTitle}
                    ?show-lifecycle-actions=${canChangeWorkItem(item, this.viewer.value)}
                    .showComplete=${!this._isHandoff(item)}
                    ?show-claim=${showClaim}
                    @wt-complete=${() => this._complete()}
                    @wt-cancel=${() => this._cancel()}
                    @wt-claim=${() => this._claim()}
                    @wt-status-change=${(e: CustomEvent<{ value?: unknown }>) => {
                        const value = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                        this._saveStatus(value);
                    }}
                    @wt-priority-change=${(e: CustomEvent<{ value?: unknown }>) => {
                        const value = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                        this._savePriority(value);
                    }}
                    @wt-assignee-change=${(e: CustomEvent<{ user_id?: unknown }>) => {
                        const userId = e.detail && typeof e.detail.user_id === 'string' ? e.detail.user_id : '';
                        this._saveAssignee(userId);
                    }}
                    @wt-due-date-change=${(e: CustomEvent<{ value?: unknown }>) => {
                        const value = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                        this._dueDateDraft = value;
                        this._saveDueDate(value);
                    }}
                    @wt-labels-change=${(e: CustomEvent<{ values?: unknown }>) => {
                        const values = e.detail && Array.isArray(e.detail.values) ? e.detail.values : [];
                        this._labelsDraft = values;
                        this._saveLabels(values);
                    }}
                    @wt-variables-change=${(e: CustomEvent<{ variables?: unknown }>) => {
                        const variables = e.detail && isPlainRecord(e.detail.variables)
                            ? e.detail.variables
                            : {};
                        this._variablesDraft = variables;
                        this._saveVariables(variables);
                    }}
                    @wt-board-open=${() => this._openBoard(item)}
                    ></worktracker-detail-inspector>
                    ${moveFailure === null
                        ? nothing
                        : html`<p class="move-error" role="alert">${moveFailure}</p>`}
                </div>
            </div>
        `;
    }

    private _renderContent(item: WorkItemRecord | null, loading: boolean) {
        return html`
            <worktracker-detail-content
                layout=${this.layout}
                work-item-id=${this.workItemId}
                title-draft=${this._titleDraft}
                .previousTitle=${item && canChangeWorkItem(item, this.viewer.value) ? this._previousTitle : null}
                ?title-updated=${!!this._previousTitle}
                ?description-updated=${this._updatedDescription}
                ?restoring-title=${this._restoringTitle}
                @wt-restore-title=${() => this._restoreTitle()}
                description-draft=${this._descriptionDraft}
                resolution-text=${item ? this._resolutionText(item) : ''}
                .resolutionFiles=${item ? this._resolutionFiles(item) : []}
                .attachments=${this._attachmentsDraft}
                .links=${item?.links}
                .descriptionVariables=${this._variablesDraft}
                ?loading=${loading}
                @wt-title-change=${(e: CustomEvent<{ value?: unknown }>) => {
                    this._previousTitle = null;
                    this._titleDraft = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                }}
                @wt-title-blur=${() => this._saveTitle()}
                @wt-description-change=${(e: CustomEvent<{ value?: unknown }>) => {
                    this._updatedDescription = false;
                    this._descriptionDraft = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                }}
                @wt-description-blur=${() => this._saveDescription()}
                @wt-attachments-change=${(e: CustomEvent<{ files?: unknown }>) => {
                    const files = e.detail && Array.isArray(e.detail.files) ? e.detail.files : [];
                    this._attachmentsDraft = files;
                    this._saveAttachments(files);
                }}
            >
                ${item && this.layout === 'panel' ? this._renderInspector(item, false) : nothing}
            </worktracker-detail-content>
        `;
    }

    private _isHandoff(item: WorkItemRecord | null): item is WorkItemRecord {
        return item !== null && item.kind === 'operator_handoff';
    }

    private _syncChatAvailability(event: Event) {
        const chat = event.currentTarget;
        if (!(chat instanceof PlatformFlowUI)) return;
        this._readyToFinish = chat.store.offline || chat.store.streaming ? null : chat.workItemId;
    }

    private _renderHitlChat(item: WorkItemRecord) {
        const policy = item.interaction_policy && typeof item.interaction_policy === 'object'
            ? item.interaction_policy
            : null;
        if (!policy || policy.mode === 'none') {
            return nothing;
        }
        const terminal = typeof item.state === 'string' && isTerminalWorkItemState(item.state);
        const canSend = !terminal && policy.can_send === true;
        const canComplete = !terminal && workItemAllowsSilentComplete(item);
        const hint = !canSend ? this.t('hitl_chat.hint_need_queue_access')
            : policy.mode === 'single_reply' ? this.t('hitl_chat.hint_single_reply') : this.t('hitl_chat.hint_takeover');
        return html`
            <section class="wt-hitl">
                <h3 class="wt-hitl-title">${this.t('hitl_chat.title')}</h3>
                ${terminal ? nothing : html`<p class="wt-hitl-hint">${hint}</p>`}
                <div class="wt-hitl-chat">
                    <platform-flow-ui
                        profile="operator_handoff"
                        display="page"
                        work-item-id=${this.workItemId}
                        base-url="/flows"
                        .readonly=${!canSend}
                        .interactionPolicy=${policy}
                        @flow-ui-ready=${this._syncChatAvailability}
                        @flow-ui-state-changed=${this._syncChatAvailability}
                    ></platform-flow-ui>
                </div>
                ${canComplete
                    ? html`
                        <div class="wt-hitl-complete">
                            <button
                                type="button"
                                class="btn btn-primary"
                                ?disabled=${this._readyToFinish !== this.workItemId || this._completeOp.busy}
                                @click=${() => void this._complete()}
                            >${this.t('hitl_chat.complete_takeover')}</button>
                        </div>
                    `
                    : nothing}
            </section>
        `;
    }

    private _renderActivity() {
        const item = this._item();
        if (!item || isOwnQuestion(item, this.viewer.value)) return nothing;
        return html`<worktracker-activity-thread
            ?embedded=${this.layout === 'page'} work-item-id=${this.workItemId}
            ?team-only=${isSupportQuestion(item)}
            subtitle=${this._isHandoff(item) ? this.t('hitl_chat.activity_internal_hint') : ''}
        ></worktracker-activity-thread>`;
    }

    override render() {
        if (!this.active) {
            return nothing;
        }
        const item = this._item();
        const loading = Boolean(this.workItemId) && !item && this._workItems.isBusy(this.workItemId);

        if (this.layout === 'inspector-only') {
            if (!item) {
                return html`<platform-empty-state loading></platform-empty-state>`;
            }
            return this._renderInspector(item, false);
        }


        const isHandoff = this._isHandoff(item);

        if (this.layout === 'page') {
            return html`
                <div class="wt-page-main">
                    <div class="wt-card wt-detail-card">
                        <div class="wt-card-section wt-detail-card-inner">
                            ${this._renderContent(item, loading)}
                            ${isHandoff ? html`
                                <hr class="wt-card-divider wt-card-divider-inset" />
                                ${this._renderHitlChat(item)}
                            ` : nothing}
                            <hr class="wt-card-divider wt-card-divider-inset" />
                            ${this._renderActivity()}
                        </div>
                    </div>
                </div>
                ${item && !this.hideInspector ? this._renderInspector(item, true) : nothing}
            `;
        }

        return html`
            <div class="wt-panel-stack">
                ${this._renderContent(item, loading)}
                ${isHandoff ? this._renderHitlChat(item) : nothing}
                ${this._renderActivity()}
            </div>
        `;
    }
}

customElements.define('work-item-detail-editor', WorkItemDetailEditor);
