/**
 * platform-work-item-board — канбан по WorkItem.state (open / in_progress / blocked / done).
 * DnD между колонками → worktracker/work_item_move { work_item_id, state }.
 */

import { countBadge } from '../styles/shared/badge.styles.js';
import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import type { OpController } from '../base/use-resource.js';
import { requireWorkItemMoveRecords } from '../events/resources/work-items.resource.js';
import type { WorkItemMoveFailure, WorkItemMoveIntent } from '../events/resources/work-items.resource.js';
import { focusWorkItemRow } from './platform-work-item-row.js';
import { workItemStateStyles } from '../styles/shared/work-item-state.styles.js';

type WorkItemState = 'open' | 'in_progress' | 'blocked' | 'done';

interface BoardColumn {
    readonly state: WorkItemState;
    readonly labelKey: string;
}

function boardColumn(state: WorkItemState, labelKey: string): BoardColumn {
    return Object.freeze({ state, labelKey });
}

const COLUMNS: readonly BoardColumn[] = Object.freeze([
    boardColumn('open', 'work_item_badge.state.open'),
    boardColumn('in_progress', 'work_item_badge.state.in_progress'),
    boardColumn('blocked', 'work_item_badge.state.blocked'),
    boardColumn('done', 'work_item_badge.state.done'),
]);

interface WorkItemBoardItem {
    work_item_id: string;
    state: string;
    [key: string]: unknown;
}

const WORK_ITEM_MIME = 'application/x-platform-work-item-id';
const COLUMN_STATES = Object.freeze(COLUMNS.map((col) => col.state));

export class PlatformWorkItemBoard extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        items: { attribute: false },
        highlights: { attribute: false },
        selectedWorkItemId: { type: String, attribute: 'selected-work-item-id' },
        _dragOverState: { state: true },
    };
    declare items: WorkItemBoardItem[];
    declare highlights?: ReadonlySet<string>;
    declare selectedWorkItemId: string;
    declare _dragOverState: string;

    private _draggingId = '';
    private _moveOp: OpController | null = null;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        workItemStateStyles,
        css`
            :host {
                display: block;
                min-width: 0;
                overflow-x: auto;
            }
            .board {
                display: grid;
                grid-auto-flow: column;
                grid-auto-columns: minmax(260px, 1fr);
                gap: var(--space-4);
                min-height: 320px;
                padding-bottom: var(--space-2);
            }
            .column {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-width: 0;
                background: var(--glass-tint-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                padding: var(--space-3);
                transition: var(--motion-transition-colors);
            }
            .column.drag-over {
                outline: 2px dashed var(--accent);
                border-color: color-mix(in srgb, var(--accent) 40%, transparent);
            }
            .column-title {
                display: flex;
                align-items: center;
                gap: var(--space-2);
                font-size: var(--text-sm);
                font-weight: var(--font-semibold);
                color: var(--text-secondary);
                padding: 0 var(--space-1) var(--space-2);
            }
            .count {
                ${countBadge}
                color: var(--text-secondary);
                background: var(--glass-tint-medium);
                margin-inline-start: auto;
            }
            .list {
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                min-height: 80px;
                flex: 1;
            }
            .empty {
                padding: var(--space-4);
                text-align: center;
                color: var(--text-tertiary);
                font-size: var(--text-xs);
            }
            .card-wrap {
                cursor: grab;
            }
            .card-wrap:active {
                cursor: grabbing;
            }
            .card-wrap.dragging {
                opacity: 0.55;
            }
            .card-wrap[aria-busy='true'] {
                outline: 1px dashed var(--accent);
                outline-offset: 2px;
            }
            .move-status,
            .move-error {
                padding: 0 var(--space-2);
                font-size: var(--text-xs);
            }
            .move-status {
                color: var(--text-tertiary);
            }
            .move-error {
                color: var(--error);
            }
            platform-work-item-row {
                background: var(--bg-elevated);
                border-radius: var(--radius-md);
                border: 1px solid var(--glass-border-subtle);
            }
        `,
    ];

    constructor() {
        super();
        this.items = [];
        this.selectedWorkItemId = '';
        this._dragOverState = '';
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this._moveOp ??= this.useOp('worktracker/work_item_move');
    }

    _moveRecords(): { pendingMoves: Readonly<Record<string, WorkItemMoveIntent>>; moveErrors: Readonly<Record<string, WorkItemMoveFailure>> } {
        if (this._moveOp === null) {
            throw new Error('platform-work-item-board: move op not ready');
        }
        return requireWorkItemMoveRecords(this._moveOp.state);
    }

    _effectiveState(item: WorkItemBoardItem, moves: { pendingMoves: Readonly<Record<string, WorkItemMoveIntent>> }): string {
        if (!item || typeof item.work_item_id !== 'string') {
            throw new Error('platform-work-item-board: item.work_item_id required');
        }
        const pending = moves.pendingMoves[item.work_item_id];
        if (pending?.state !== undefined) {
            return pending.state;
        }
        if (typeof item.state !== 'string' || item.state.length === 0) {
            throw new Error('platform-work-item-board: item.state required');
        }
        return item.state;
    }

    _itemsForState(state: string, moves: { pendingMoves: Readonly<Record<string, WorkItemMoveIntent>> }): WorkItemBoardItem[] {
        if (!Array.isArray(this.items)) {
            return [];
        }
        return this.items.filter((item: WorkItemBoardItem) => item && this._effectiveState(item, moves) === state);
    }

    _onDragStart(event: DragEvent, workItemId: string): void {
        if (!(event.dataTransfer instanceof DataTransfer)) {
            throw new Error('platform-work-item-board: DataTransfer required');
        }
        if (typeof workItemId !== 'string' || workItemId.length === 0) {
            throw new Error('platform-work-item-board: work_item_id required');
        }
        event.dataTransfer.setData(WORK_ITEM_MIME, workItemId);
        event.dataTransfer.effectAllowed = 'move';
        this._draggingId = workItemId;
    }

    _onDragEnd(): void {
        this._draggingId = '';
        this._dragOverState = '';
    }

    _onDragOver(event: DragEvent, state: string): void {
        if (typeof this._draggingId !== 'string' || this._draggingId.length === 0) {
            return;
        }
        event.preventDefault();
        if (event.dataTransfer instanceof DataTransfer) {
            event.dataTransfer.dropEffect = 'move';
        }
        if (this._dragOverState !== state) {
            this._dragOverState = state;
        }
    }

    _onDragLeave(event: DragEvent, state: string): void {
        const current = event.currentTarget;
        const related = event.relatedTarget;
        if (current instanceof Node && related instanceof Node && current.contains(related)) {
            return;
        }
        if (this._dragOverState === state) {
            this._dragOverState = '';
        }
    }

    async _onDrop(event: DragEvent, state: WorkItemState): Promise<void> {
        event.preventDefault();
        this._dragOverState = '';
        if (!(event.dataTransfer instanceof DataTransfer)) {
            throw new Error('platform-work-item-board: DataTransfer required');
        }
        if (!COLUMN_STATES.includes(state)) {
            throw new Error(`platform-work-item-board: unsupported state ${state}`);
        }
        const workItemId = event.dataTransfer.getData(WORK_ITEM_MIME);
        if (typeof workItemId !== 'string' || workItemId.length === 0) {
            return;
        }
        const source = Array.isArray(this.items)
            ? this.items.find((item: WorkItemBoardItem) => item && item.work_item_id === workItemId)
            : null;
        if (!source) {
            return;
        }
        const currentState = this._effectiveState(source, this._moveRecords());
        if (currentState === state) {
            return;
        }
        if (!this._moveOp) {
            throw new Error('platform-work-item-board: move op not ready');
        }
        const result = await this._moveOp.run({ work_item_id: workItemId, state });
        if (result === null) {
            return;
        }
        this.emit('work-item-changed', { work_item_id: workItemId, state });
    }

    focusItem(id: string): void {
        focusWorkItemRow(this.renderRoot, id);
    }

    override render(): TemplateResult {
        const moves = this._moveOp === null ? null : this._moveRecords();
        return html`
            <div class="board">
                ${COLUMNS.map((col) => {
                    const colItems = moves === null ? [] : this._itemsForState(col.state, moves);
                    const isOver = this._dragOverState === col.state;
                    return html`
                        <section
                            class="column ${isOver ? 'drag-over' : ''}"
                            data-state=${col.state}
                            @dragover=${(e: DragEvent) => this._onDragOver(e, col.state)}
                            @dragleave=${(e: DragEvent) => this._onDragLeave(e, col.state)}
                            @drop=${(e: DragEvent) => this._onDrop(e, col.state)}
                        >
                            <div class="column-title">
                                <span class="state-dot" data-state=${col.state} aria-hidden="true"></span>
                                <span>${this.t(col.labelKey)}</span>
                                <span class="count">${colItems.length}</span>
                            </div>
                            <div class="list">
                                ${colItems.length === 0
                                    ? html`<div class="empty">${this.t('work_item.board_empty')}</div>`
                                    : colItems.map((item) => {
                                        const pending = moves === null ? undefined : moves.pendingMoves[item.work_item_id];
                                        const moving = pending !== undefined;
                                        const failure = moves === null || moving ? undefined : moves.moveErrors[item.work_item_id];
                                        const shown = pending?.state !== undefined ? { ...item, state: pending.state } : item;
                                        return html`
                                            <div
                                                class="card-wrap ${this._draggingId === item.work_item_id ? 'dragging' : ''}"
                                                aria-busy=${moving ? 'true' : 'false'}
                                                draggable="true"
                                                @dragstart=${(e: DragEvent) => this._onDragStart(e, item.work_item_id)}
                                                @dragend=${() => this._onDragEnd()}
                                            >
                                                <platform-work-item-row
                                                    data-no-default-nav
                                                    .item=${shown}
                                                    ?changed=${this.highlights?.has(item.work_item_id)}
                                                    ?selected=${item.work_item_id === this.selectedWorkItemId}
                                                ></platform-work-item-row>
                                                ${moving
                                                    ? html`<div class="move-status" role="status">${this.t('board_move_pending', null, 'worktracker')}</div>`
                                                    : nothing}
                                                ${failure !== undefined
                                                    ? html`<div class="move-error" role="alert">${failure.message}</div>`
                                                    : nothing}
                                            </div>
                                        `;
                                    })}
                            </div>
                        </section>
                    `;
                })}
            </div>
        `;
    }
}

customElements.define('platform-work-item-board', PlatformWorkItemBoard);
