/**
 * platform-work-item-detail — cross-service panel/page редактор WorkItem.
 * Визуальный канон совпадает с worktracker `work-item-detail-panel` + content/inspector
 * Мутации — worktracker/work_item_* фабрики.
 */

import { denseControl } from '../styles/shared/control.styles.js';
import './worktracker-activity-thread.js';
import { isOwnQuestion, isSupportQuestion, isTerminalWorkItemState } from '../utils/work-item-state.js';
import { isLoadedWorkItem, workItemAssigneeUserId, type LoadedWorkItem } from '../utils/work-item-display.js';
import { workItemStateStyles } from '../styles/shared/work-item-state.styles.js';
import { before } from '../utils/instant.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { WorkItemLookup } from '../base/work-item-lookup.js';
import { TEAM_EVENTS } from '../events/reducers/team.js';
import { openWorkItemDetail, navigateToWorkItemPage } from '../utils/work-item-deeplink.js';
import type { ServiceNavigator } from '../utils/linked-objects.js';
import { renderAssigneeInitials, renderWorkItemRelations, renderWorkItemNotes, taskPanelStyles, renderTaskPanelHeader, renderTaskTitle } from './work-item-notes.js';
import './platform-icon.js';
import './platform-button.js';
import './fields/platform-field.js';
import './platform-spinner.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import type { OpController, ResourceController } from '../base/use-resource.js';
import { requireWorkItemMoveRecords } from '../events/resources/work-items.resource.js';
import type { SelectController } from '../events/select-controller.js';
import { isPlainRecord } from '../events/payload.js';

interface TeamMemberRecord {
    user_id?: unknown;
    name?: unknown;
    [key: string]: unknown;
}

interface FileRefRecord {
    file_id: string;
    [key: string]: unknown;
}

const STATES = Object.freeze(['open', 'in_progress', 'blocked', 'done', 'cancelled', 'failed']);
const PRIORITIES = Object.freeze(['low', 'normal', 'high', 'urgent']);

function isFileRef(value: unknown): value is FileRefRecord {
    return isPlainRecord(value) && typeof value.file_id === 'string';
}

function _cloneFileRefs(files: unknown): FileRefRecord[] {
    if (!Array.isArray(files)) {
        return [];
    }
    return files.filter((file): file is FileRefRecord => isFileRef(file));
}

export class PlatformWorkItemDetail extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        workItemId: { type: String, attribute: 'work-item-id' },
        item: { attribute: false },
        layout: { type: String, reflect: true },
        navigateRelated: { attribute: false },
        source: { type: String },
        _titleDraft: { state: true },
        _descriptionDraft: { state: true },
        _dueDraft: { state: true },
        _attachmentsDraft: { state: true },
    }
    declare workItemId: string;
    declare item: LoadedWorkItem | null;
    declare layout: string;
    declare navigateRelated?: ServiceNavigator;
    declare source: string;
    declare _titleDraft: string;
    declare _descriptionDraft: string;
    declare _dueDraft: string;
    declare _attachmentsDraft: FileRefRecord[];
    private draftSource: LoadedWorkItem | null = null;

    private readonly viewer = this.select(state => state.auth.user?.user_id);
    private readonly lookup = new WorkItemLookup(this, () => {
        const id = this.workItemId;
        if (this.layout === 'embed') return id;
        return !id || this.item?.work_item_id === id || this._items?.byId[id] ? '' : id;
    });
    private _items: ResourceController | null;
    private _moveOp: OpController | null;
    private _assignOp: OpController | null;
    private _teamSel: SelectController<TeamMemberRecord[]>;
    private _teamLoadingSel: SelectController<boolean>;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        workItemStateStyles,
        taskPanelStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                height: 100%;
                background: var(--island-bg);
                container-type: inline-size;
            }
            :host([layout='embed']) {
                height: auto;
                background: transparent;
            }
            :host([layout='embed']) .body {
                padding: 0;
                overflow: visible;
            }
            .cta-btn {
                ${denseControl}
                display: inline-flex;
                align-items: center;
                padding: 0 var(--space-3);
                border: 1px solid var(--glass-border-subtle);
                background: var(--glass-tint-subtle);
                color: var(--text-primary);
                font: inherit;
                font-size: var(--text-sm);
                cursor: pointer;
            }
            .cta-btn:hover {
                background: var(--glass-tint-medium);
            }
            .body {
                flex: 1;
                min-height: 0;
                overflow-y: auto;
                padding: var(--space-4);
                display: flex;
                flex-direction: column;
                gap: var(--space-4);
            }
            .title-block {
                --title-size: clamp(var(--text-xl), 5cqi, var(--text-3xl));
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
                width: 100%;
            }
            .inspector {
                display: flex;
                flex-direction: column;
                gap: var(--space-1);
                min-width: 0;
                width: 100%;
                padding-top: var(--space-2);
                border-top: var(--worktracker-divider);
            }
            .inspector-row {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                min-height: var(--worktracker-inspector-row-height);
                min-width: 0;
            }
            .move-status,
            .move-error {
                margin: var(--space-1) 0 0;
                font-size: var(--text-xs);
            }
            .move-status { color: var(--text-tertiary); }
            .move-error { color: var(--error); }
            .inspector-label {
                flex: 0 0 var(--worktracker-inspector-label-width);
                font-size: var(--text-sm);
                color: var(--text-secondary);
                min-width: 0;
            }
            .inspector-control {
                flex: 1;
                min-width: 0;
                display: flex;
                align-items: center;
            }
            .inspector-control > platform-field {
                flex: 1;
            }
            .inspector-control platform-spinner {
                width: 16px;
                height: 16px;
            }
            .empty {
                padding: var(--space-6);
                color: var(--text-tertiary);
                text-align: center;
            }
            .loading {
                display: flex;
                justify-content: center;
                padding: var(--space-8);
            }
        `,
    ];

    constructor() {
        super();
        this.workItemId = '';
        this.item = null;
        this.layout = 'panel';
        this.source = '';
        this._titleDraft = '';
        this._descriptionDraft = '';
        this._dueDraft = '';
        this._attachmentsDraft = [];
        this._items = null;
        this._moveOp = null;
        this._assignOp = null;
        this._teamSel = this.select((s) => s.team.members);
        this._teamLoadingSel = this.select((s) => s.team.loading);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._items ??= this.useResource('worktracker/work_items', { autoload: false });
        this._moveOp ??= this.useOp('worktracker/work_item_move');
        this._assignOp ??= this.useOp('worktracker/work_item_assign');
    }

    protected override willUpdate(changed: PropertyValues): void {
        super.willUpdate(changed);
        const item = this._resolved();
        if (item === this.draftSource) return;
        if (item) {
            const previous = this.draftSource?.work_item_id === item.work_item_id ? this.draftSource : null;
            if (!previous) this._ensureTeamMembers();
            this._hydrateDrafts(item, previous);
        }
        this.draftSource = item;
    }

    _ensureTeamMembers(): void {
        const members = this._teamSel.value;
        const loading = this._teamLoadingSel.value;
        if (members.length === 0 && !loading) {
            this.dispatch(TEAM_EVENTS.MEMBERS_LOAD_REQUESTED, null);
        }
    }

    _resolved(): LoadedWorkItem | null {
        if (this.layout === 'embed') return this.lookup.value;
        const supplied = this.item;
        const id = this.workItemId || supplied?.work_item_id;
        const cached = id ? this._items?.byId[id] : null;
        if (isLoadedWorkItem(cached) && (!isLoadedWorkItem(supplied) || supplied.work_item_id !== id
            || (typeof supplied.updated_at === 'string' && typeof cached.updated_at === 'string'
                && !before(cached.updated_at, supplied.updated_at)))) return cached;
        if (isLoadedWorkItem(supplied) && supplied.work_item_id === id) return supplied;
        return this.lookup.value;
    }

    _hydrateDrafts(item: LoadedWorkItem, previous: LoadedWorkItem | null): void {
        // Pushes update untouched fields while preserving edits still in progress.
        if (!previous || this._titleDraft === (previous.title ?? '')) this._titleDraft = item.title ?? '';
        if (!previous || this._descriptionDraft === (previous.description ?? '')) {
            this._descriptionDraft = typeof item.description === 'string' ? item.description : '';
        }
        if (!previous || this._dueDraft === (previous.due_date ?? '')) this._dueDraft = item.due_date ?? '';
        if (!previous || previous.attachments !== item.attachments) this._attachmentsDraft = _cloneFileRefs(item.attachments);
    }

    async _patch(fields: Record<string, unknown>): Promise<void> {
        const item = this._resolved();
        if (!item) {
            throw new Error('platform-work-item-detail: no item');
        }
        const items = this._items;
        if (items === null) {
            throw new Error('platform-work-item-detail: work items resource required');
        }
        items.update(item.work_item_id, fields);
        this.emit('work-item-changed', { work_item_id: item.work_item_id, fields });
    }

    async _setState(state: unknown): Promise<void> {
        const item = this._resolved();
        if (!item) {
            throw new Error('platform-work-item-detail: no item');
        }
        if (item.state && isTerminalWorkItemState(item.state)) {
            return;
        }
        const moveOp = this._moveOp;
        if (moveOp === null) {
            throw new Error('platform-work-item-detail: move op required');
        }
        const moved = await moveOp.run({ work_item_id: item.work_item_id, state });
        if (moved === null) {
            return;
        }
        this.emit('work-item-changed', { work_item_id: item.work_item_id, state });
    }

    async _saveTitle(): Promise<void> {
        const item = this._resolved();
        if (!item) {
            return;
        }
        const title = typeof this._titleDraft === 'string' ? this._titleDraft.trim() : '';
        if (!title || title === item.title) {
            return;
        }
        await this._patch({ title });
    }

    async _saveDescription(): Promise<void> {
        const item = this._resolved();
        if (!item) {
            return;
        }
        const description = typeof this._descriptionDraft === 'string' ? this._descriptionDraft : '';
        const current = typeof item.description === 'string' ? item.description : '';
        if (description === current) {
            return;
        }
        await this._patch({ description });
    }

    async _saveDue(value: unknown): Promise<void> {
        const item = this._resolved();
        if (!item) {
            return;
        }
        const normalized = typeof value === 'string' && value.length > 0
            ? value
            : null;
        const current = typeof item.due_date === 'string' ? item.due_date : null;
        this._dueDraft = normalized === null ? '' : normalized;
        if (normalized === current) {
            return;
        }
        await this._patch({ due_date: normalized });
    }

    async _saveAssignee(userId: unknown): Promise<void> {
        const item = this._resolved();
        if (!item) {
            throw new Error('platform-work-item-detail: no item');
        }
        const assignment = typeof userId !== 'string' || userId.length === 0
            ? { assignee_kind: 'unassigned' }
            : { assignee_kind: 'users', user_ids: [userId] };
        const assignOp = this._assignOp;
        if (assignOp === null) {
            throw new Error('platform-work-item-detail: assign op required');
        }
        const result = await assignOp.run({
            work_item_id: item.work_item_id,
            assignment,
        });
        if (!isLoadedWorkItem(result) || result.work_item_id !== this._resolved()?.work_item_id) return;
        this.emit('work-item-changed', { work_item_id: item.work_item_id });
    }

    async _saveAttachments(files: unknown): Promise<void> {
        this._attachmentsDraft = _cloneFileRefs(files);
        await this._patch({ attachments: this._attachmentsDraft });
    }

    _openFull(): void {
        const item = this._resolved();
        if (!item) {
            throw new Error('platform-work-item-detail: no item');
        }
        if (this.bus) {
            navigateToWorkItemPage(item.work_item_id, this.bus, { from: this.source });
            return;
        }
        openWorkItemDetail(item.work_item_id, this.bus);
    }

    _teamOptions(): { value: string; label: string }[] {
        const members = this._teamSel.value;
        if (!Array.isArray(members)) {
            return [];
        }
        const values = [];
        for (const member of members) {
            if (!member || typeof member.user_id !== 'string' || member.user_id.length === 0) {
                continue;
            }
            const name = typeof member.name === 'string' && member.name.length > 0
                ? member.name
                : member.user_id;
            values.push({ value: member.user_id, label: name });
        }
        return values;
    }

    _renderAssigneeControl(item: LoadedWorkItem): TemplateResult {
        const assignee = workItemAssigneeUserId(item);
        const teamOptions = this._teamOptions();
        const loading = Boolean(this._teamLoadingSel.value);

        if (teamOptions.length === 0 && loading) {
            return html`<platform-spinner></platform-spinner>`;
        }

        return html`
            <platform-field
                type="enum"
                mode="edit"
                pill-density="dense"
                pill-embed
                .label=${''}
                aria-label=${this.t('work_item.assignee_label')}
                .value=${assignee}
                .config=${{
                    values: [
                        { value: '', label: this.t('work_item.row_unassigned') },
                        ...teamOptions,
                    ],
                }}
                @change=${(e: CustomEvent<{ value?: unknown }>) => void this._saveAssignee(e.detail?.value)}
            >${renderAssigneeInitials(teamOptions, assignee)}</platform-field>
        `;
    }

    _renderInspector(item: LoadedWorkItem): TemplateResult {
        const state = typeof item.state === 'string' && STATES.includes(item.state) ? item.state : 'open';
        const priority = typeof item.priority === 'string' && PRIORITIES.includes(item.priority) ? item.priority : 'normal';
        const terminal = isTerminalWorkItemState(state);

        const moves = this._moveOp === null || typeof item.work_item_id !== 'string'
            ? null
            : requireWorkItemMoveRecords(this._moveOp.state);
        const pending = moves === null ? undefined : moves.pendingMoves[item.work_item_id];
        const moving = pending !== undefined;
        const shownState = pending?.state ?? state;
        const failure = moves === null || moving ? undefined : moves.moveErrors[item.work_item_id];

        return html`
            <section class="inspector" aria-label=${this.t('work_item.section_properties')}>
                <div class="inspector-row">
                    <span class="inspector-label">${this.t('work_item.state_label')}</span>
                    <div class="inspector-control">
                        <platform-field
                            type="enum"
                            mode="edit"
                            pill-density="dense"
                            pill-embed
                            .label=${''}
                            aria-label=${this.t('work_item.state_label')}
                            class="status-control" .value=${shownState}
                            ?disabled=${terminal || moving}
                            .config=${{
                                values: STATES.map((s) => ({
                                    value: s,
                                    label: this.t(`work_item_badge.state.${s}`),
                                })),
                            }}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => void this._setState(e.detail?.value)}
                        >
                            <span slot="prefix" class="state-dot" data-state=${shownState} aria-hidden="true"></span>
                        </platform-field>
                        ${moving
                            ? html`<div class="move-status" role="status">${this.t('board_move_pending', null, 'worktracker')}</div>`
                            : nothing}
                        ${failure !== undefined
                            ? html`<div class="move-error" role="alert">${failure.message}</div>`
                            : nothing}
                    </div>
                </div>
                <div class="inspector-row">
                    <span class="inspector-label">${this.t('work_item.priority_label')}</span>
                    <div class="inspector-control">
                        <platform-field
                            type="enum"
                            mode="edit"
                            pill-density="dense"
                            pill-embed
                            aria-label=${this.t('work_item.priority_label')}
                            .label=${''}
                            .value=${priority}
                            .config=${{
                                values: PRIORITIES.map((p) => ({
                                    value: p,
                                    label: this.t(`work_item_badge.priority.${p}`),
                                })),
                            }}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => void this._patch({ priority: e.detail?.value })}
                        ></platform-field>
                    </div>
                </div>
                <div class="inspector-row">
                    <span class="inspector-label">${this.t('work_item.due_label')}</span>
                    <div class="inspector-control">
                        <platform-field
                            type="datetime"
                            mode="edit"
                            pill-density="dense"
                            pill-embed
                            .label=${''}
                            aria-label=${this.t('work_item.due_label')}
                            .placeholder=${this.t('work_item.set_due')}
                            .value=${this._dueDraft}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => void this._saveDue(e.detail?.value)}
                        ></platform-field>
                    </div>
                </div>
                <div class="inspector-row">
                    <span class="inspector-label">${this.t('work_item.assignee_label')}</span>
                    <div class="inspector-control">
                        ${this._renderAssigneeControl(item)}
                    </div>
                </div>
            </section>
        `;
    }

    override render(): TemplateResult {
        const item = this._resolved();
        if (!item) {
            const loading = this.lookup.busy;
            return loading
                ? html`<div class="loading"><platform-spinner></platform-spinner></div>`
                : html`<div class="empty" role="status">${this.t('work_item_preview.not_found')}</div>`;
        }
        if (this.layout === 'embed' && isSupportQuestion(item)) {
            return html`<div class="body">
                <h3>${item.title}</h3>
                ${isOwnQuestion(item, this.viewer.value) ? nothing : html`<worktracker-activity-thread
                    embedded team-only work-item-id=${item.work_item_id}></worktracker-activity-thread>`}
                ${renderWorkItemRelations(this, {workItemId:item.work_item_id, links:item.links, files:this._attachmentsDraft})}
            </div>`;
        }
        const showClose = this.layout === 'panel';

        return html`
            ${this.layout === 'embed' ? nothing : renderTaskPanelHeader(this, () => this._openFull(),
                showClose ? () => this.emit('close-requested', null) : undefined,
                item.kind === 'operator_handoff' ? html`
                    <button type="button" class="cta-btn" @click=${() => this._openFull()}>
                        ${this.t('work_item.open_in_tasks')}
                    </button>` : nothing)}
            <div class="body">
                <div class="title-block">
                    ${renderTaskTitle(this, this._titleDraft, value => { this._titleDraft = value; }, () => this._saveTitle())}
                </div>
                ${/^wi_contract_[a-f0-9]{32}$/.test(item.work_item_id) ? html`
                    <a class="btn btn-primary" download href=${`/frontend/api/companies/contracts/${item.work_item_id}`}>
                        ${this.t('agreement.contract_copy')}
                    </a>` : nothing}
                ${this.layout === 'panel' ? nothing : this._renderInspector(item)}
                ${renderWorkItemNotes(this, {
                    workItemId: item.work_item_id,
                    layout: this.layout,
                    properties: this.layout === 'panel' ? this._renderInspector(item) : nothing,
                    description: this._descriptionDraft,
                    files: this._attachmentsDraft,
                    links: item.links,
                    navigateRelated: this.navigateRelated,
                    onEdit: value => { this._descriptionDraft = value; },
                    onBlur: () => this._saveDescription(),
                    onFiles: files => this._saveAttachments(files),
                })}
            </div>
        `;
    }
}

customElements.define('platform-work-item-detail', PlatformWorkItemDetail);
