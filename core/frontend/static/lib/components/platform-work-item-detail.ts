/**
 * platform-work-item-detail — cross-service panel/page редактор WorkItem.
 * Визуальный канон совпадает с worktracker `work-item-detail-panel` + content/inspector
 * Мутации — worktracker/work_item_* фабрики.
 */

import { isLoadedWorkItem, workItemAssigneeUserId, type LoadedWorkItem } from '../utils/work-item-display.js';
import { before } from '../utils/instant.js';
import { html, css, nothing } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { WorkItemLookup } from '../base/work-item-lookup.js';
import { TEAM_EVENTS } from '../events/reducers/team.js';
import { openWorkItemDetail, navigateToWorkItemPage } from '../utils/work-item-deeplink.js';
import { buildWorkItemFileCreateSpecJson } from '../utils/file-create-spec.js';
import './platform-icon.js';
import './platform-button.js';
import './fields/platform-field.js';
import './platform-markdown-editor.js';
import './platform-file-attachments.js';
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
const TERMINAL = Object.freeze(new Set(['done', 'cancelled', 'failed']));

function isFileRef(value: unknown): value is FileRefRecord {
    return isPlainRecord(value) && typeof value.file_id === 'string';
}

function _networkleEntityId(item: LoadedWorkItem | null | undefined): string {
    if (!item || !Array.isArray(item.links)) {
        return '';
    }
    for (const link of item.links) {
        if (!isPlainRecord(link)) {
            continue;
        }
        if (link && link.link_kind === 'networkle_entity' && typeof link.entity_id === 'string') {
            return link.entity_id;
        }
    }
    return '';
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
        showGraphLink: { type: Boolean, attribute: 'show-graph-link' },
        _titleDraft: { state: true },
        _descriptionDraft: { state: true },
        _dueDraft: { state: true },
        _attachmentsDraft: { state: true },
    }
    declare workItemId: string;
    declare item: LoadedWorkItem | null;
    declare layout: string;
    declare showGraphLink: boolean;
    declare _titleDraft: string;
    declare _descriptionDraft: string;
    declare _dueDraft: string;
    declare _attachmentsDraft: FileRefRecord[];
    private draftSource: LoadedWorkItem | null = null;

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
        css`
            :host {
                display: flex;
                flex-direction: column;
                min-height: 0;
                height: 100%;
                background: var(--bg-primary);
            }
            :host([layout='embed']) {
                height: auto;
                background: transparent;
            }
            :host([layout='embed']) .body {
                padding: 0;
                overflow: visible;
            }
            .head {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: var(--space-2);
                padding: var(--space-3) var(--space-4);
                border-bottom: 1px solid var(--glass-border-subtle);
                flex-shrink: 0;
            }
            .head-title {
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-secondary);
            }
            .head-actions {
                display: flex;
                align-items: center;
                gap: var(--space-1);
            }
            .icon-btn {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 32px;
                height: 32px;
                border: none;
                border-radius: var(--radius-md);
                background: transparent;
                color: var(--text-secondary);
                cursor: pointer;
            }
            .icon-btn:hover {
                background: var(--glass-tint-medium);
                color: var(--text-primary);
            }
            .cta-btn {
                display: inline-flex;
                align-items: center;
                min-height: 32px;
                padding: 0 var(--space-3);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-md);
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
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
                width: 100%;
            }
            .desc-editor {
                width: 100%;
                min-width: 0;
                color: var(--text-secondary);
                --editor-min-height: 120px;
            }
            :host([layout='page']) .desc-editor {
                --editor-min-height: 160px;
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
            .inspector-title {
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                color: var(--text-tertiary);
                text-transform: uppercase;
                letter-spacing: 0.04em;
                margin: 0 0 var(--space-2);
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
                font-size: var(--text-xs);
                color: var(--text-tertiary);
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
            .section-label {
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-secondary);
                margin: 0 0 var(--space-2);
            }
            .actions {
                display: flex;
                flex-wrap: wrap;
                gap: var(--space-2);
                padding-top: var(--space-2);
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
        this.showGraphLink = false;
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
        if (item.state && TERMINAL.has(item.state)) {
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
            navigateToWorkItemPage(item.work_item_id, this.bus, { from: 'networkle' });
            return;
        }
        openWorkItemDetail(item.work_item_id, this.bus);
    }

    _openGraph(): void {
        const item = this._resolved();
        const entityId = item ? _networkleEntityId(item) : '';
        if (!entityId) {
            throw new Error('platform-work-item-detail: no networkle_entity link');
        }
        this.emit('open-networkle-entity', { entity_id: entityId });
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
                .value=${assignee}
                .config=${{
                    values: [
                        { value: '', label: this.t('work_item.row_unassigned') },
                        ...teamOptions,
                    ],
                }}
                @change=${(e: CustomEvent<{ value?: unknown }>) => void this._saveAssignee(e.detail?.value)}
            ></platform-field>
        `;
    }

    _renderInspector(item: LoadedWorkItem): TemplateResult {
        const state = typeof item.state === 'string' && STATES.includes(item.state) ? item.state : 'open';
        const priority = typeof item.priority === 'string' && PRIORITIES.includes(item.priority) ? item.priority : 'normal';
        const terminal = TERMINAL.has(state);

        const moves = this._moveOp === null || typeof item.work_item_id !== 'string'
            ? null
            : requireWorkItemMoveRecords(this._moveOp.state);
        const pending = moves === null ? undefined : moves.pendingMoves[item.work_item_id];
        const moving = pending !== undefined;
        const shownState = pending?.state ?? state;
        const failure = moves === null || moving ? undefined : moves.moveErrors[item.work_item_id];

        return html`
            <section class="inspector">
                <h3 class="inspector-title">${this.t('work_item.section_properties')}</h3>
                <div class="inspector-row">
                    <span class="inspector-label">${this.t('work_item.state_label')}</span>
                    <div class="inspector-control">
                        <platform-field
                            type="enum"
                            mode="edit"
                            pill-density="dense"
                            pill-embed
                            .label=${''}
                            .value=${shownState}
                            ?disabled=${terminal || moving}
                            .config=${{
                                values: STATES.map((s) => ({
                                    value: s,
                                    label: this.t(`work_item_badge.state.${s}`),
                                })),
                            }}
                            @change=${(e: CustomEvent<{ value?: unknown }>) => void this._setState(e.detail?.value)}
                        ></platform-field>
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
        const entityId = _networkleEntityId(item);
        const showClose = this.layout === 'panel';

        return html`
            ${this.layout === 'embed' ? nothing : html`<div class="head">
                <span class="head-title">${this.t('work_item.detail_title')}</span>
                <div class="head-actions">
                    ${item.kind === 'operator_handoff' ? html`
                        <button
                            type="button"
                            class="cta-btn"
                            @click=${() => this._openFull()}
                        >${this.t('work_item.open_in_tasks')}</button>
                    ` : nothing}
                    <button
                        type="button"
                        class="icon-btn"
                        @click=${() => this._openFull()}
                        aria-label=${this.t('work_item.open_full')}
                        title=${this.t('work_item.open_full')}
                    >
                        <platform-icon name="expand" size="18"></platform-icon>
                    </button>
                    ${showClose
                        ? html`
                            <button
                                type="button"
                                class="icon-btn"
                                @click=${() => this.emit('close-requested', null)}
                                aria-label=${this.t('work_item.close_panel')}
                                title=${this.t('work_item.close_panel')}
                            >
                                <platform-icon name="x" size="18"></platform-icon>
                            </button>
                          `
                        : nothing}
                </div>
            </div>`}
            <div class="body">
                <div class="title-block">
                    <platform-field
                        heading
                        aria-label=${this.t('work_item.detail_title')}
                        type="string"
                        mode="edit"
                        pill-embed
                        pill-density=${this.layout === 'page' ? 'default' : 'dense'}
                        .label=${''}
                        .value=${this._titleDraft}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            this._titleDraft = typeof e.detail?.value === 'string' ? e.detail.value : '';
                        }}
                        @focusout=${() => this._saveTitle()}
                    ></platform-field>
                    <platform-markdown-editor
                        class="desc-editor"
                        variant="embed"
                        .value=${this._descriptionDraft}
                        .enableVariables=${true}
                        .label=${this.t('work_item.description_label')}
                        .placeholder=${this.t('work_item.empty_description')}
                        .showHeader=${true}
                        .showPreview=${false}
                        .showHint=${false}
                        @change=${(e: CustomEvent<{ value?: unknown }>) => {
                            const value = e.detail && typeof e.detail.value === 'string' ? e.detail.value : '';
                            this._descriptionDraft = value;
                        }}
                        @blur=${() => this._saveDescription()}
                    ></platform-markdown-editor>
                </div>

                <section>
                    <h4 class="section-label">${this.t('work_item.section_attachments')}</h4>
                    <platform-file-attachments
                        .files=${this._attachmentsDraft}
                        .uploadSpec=${buildWorkItemFileCreateSpecJson({ workItemId: item.work_item_id })}
                        open-source="platform_work_item_attachments"
                        @files-change=${(e: CustomEvent<{ files?: unknown }>) => {
                            const files = e.detail && Array.isArray(e.detail.files) ? e.detail.files : [];
                            void this._saveAttachments(files);
                        }}
                    ></platform-file-attachments>
                </section>

                ${this._renderInspector(item)}

                ${this.showGraphLink && entityId
                    ? html`
                        <div class="actions">
                            <platform-button variant="ghost" @click=${() => this._openGraph()}>
                                ${this.t('work_item.open_entity')}
                            </platform-button>
                        </div>
                      `
                    : nothing}
            </div>
        `;
    }
}

customElements.define('platform-work-item-detail', PlatformWorkItemDetail);
