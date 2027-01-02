/**
 * Выбор доски — Linear-style project switcher.
 */

import { menuItem, menuList } from '@platform/lib/styles/shared/action-menu.styles.js';
import { ChangedEntries } from '@platform/lib/platform-element/change-highlight.js';
import { changeStyles } from '@platform/lib/styles/shared/records.styles.js';
import { html, css } from 'lit';
import { PlatformElement } from '@platform/lib/platform-element/index.js';

interface WorktrackerBoard {
    board_id?: string;
    name?: string;
    [key: string]: unknown;
}
import '@platform/lib/components/platform-icon.js';

export class WorktrackerBoardPicker extends PlatformElement {
    static i18nNamespace = 'worktracker';
    declare boards: WorktrackerBoard[];
    declare activeBoardId: string;
    declare menuOpen: boolean;
    declare loading: boolean;


    static override properties = {
        boards: { type: Array },
        activeBoardId: { type: String, attribute: 'active-board-id' },
        menuOpen: { type: Boolean, attribute: 'menu-open', reflect: true },
        loading: { type: Boolean, reflect: true },
    };

    static override styles = [
        PlatformElement.styles,
        css`
            :host {
                position: relative;
                display: inline-flex;
                min-width: 0;
            }
            .trigger {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                max-width: min(320px, 100%);
                padding: var(--space-1) var(--space-2);
                border: 1px solid transparent;
                border-radius: var(--radius-full);
                background: transparent;
                color: var(--text-primary);
                font-size: var(--text-xl);
                font-weight: var(--font-semibold);
                letter-spacing: var(--tracking-tight);
                cursor: pointer;
                transition: var(--motion-transition-interactive);
            }
            .trigger:hover,
            :host([menu-open]) .trigger {
                background: var(--glass-solid-subtle);
                border-color: var(--glass-border-subtle);
            }
            .trigger-name {
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .chevron {
                flex-shrink: 0;
                color: var(--text-tertiary);
            }
            .menu {
                position: absolute;
                top: calc(100% + 6px);
                left: 0;
                z-index: var(--platform-popover-z-index);
                min-width: 220px;
                max-width: min(360px, 90vw);
                max-height: min(420px, 60vh);
                overflow-y: auto;
                ${menuList}
            }
            .item { ${menuItem} }
            .item:hover {
                background: var(--glass-solid-medium);
            }
            .item.active {
                background: var(--accent-subtle);
                color: var(--accent);
            }
            .item.create {
                color: var(--text-secondary);
                border-top: 1px solid var(--glass-border-subtle);
                margin-top: var(--space-1);
            }
            .empty-label {
                padding: var(--space-3);
                font-size: var(--text-sm);
                color: var(--text-tertiary);
            }
        `,
        changeStyles,
    ];

    constructor() {
        super();
        this.boards = [];
        this.activeBoardId = '';
        this.menuOpen = false;
        this.loading = false;
        this._onDocClick = this._onDocClick.bind(this);
    }

    override connectedCallback() {
        super.connectedCallback();
        this.useDomEvent(document, 'click', this._onDocClick);
    }


    private _onDocClick(event: Event) {
        if (!this.menuOpen) {
            return;
        }
        const path = event.composedPath();
        if (path.includes(this)) {
            return;
        }
        this.menuOpen = false;
    }

    _activeBoard() {
        if (!Array.isArray(this.boards)) {
            return null;
        }
        const found = this.boards.find((board) => board.board_id === this.activeBoardId);
        return found === undefined ? null : found;
    }

    private _toggleOpen(event: Event) {
        event.stopPropagation();
        this.menuOpen = !this.menuOpen;
    }

    private _selectBoard(boardId: string, event: Event) {
        event.stopPropagation();
        this.menuOpen = false;
        this.emit('board-select', { board_id: boardId });
    }

    private _requestCreate(event: Event) {
        event.stopPropagation();
        this.menuOpen = false;
        this.emit('create-board');
    }

    private readonly company = this.select(s => s.auth.activeCompanyId);
    private readonly changes = new ChangedEntries(this);

    override updated() {
        this.changes.revealOnce(id => this.renderRoot.querySelector<HTMLElement>(`[data-entry="${CSS.escape(id)}"]`));
    }

    override render() {
        const activeBoard = this._activeBoard();
        const label = activeBoard && typeof activeBoard.name === 'string'
            ? activeBoard.name
            : this.t('board_picker.placeholder');
        const boards = Array.isArray(this.boards) ? this.boards : [];
        if (!this.loading) {
            this.changes.observe(String(this.company.value), boards, row => row.board_id ?? '', row => row.name ?? '');
        }

        return html`
            <button type="button" class="trigger"
                ?data-remote-change=${boards.some(board => this.changes.has(board.board_id ?? ''))}
                @click=${(e: Event) => this._toggleOpen(e)} ?disabled=${this.loading}>
                <platform-icon name="list-check" size="18"></platform-icon>
                <span class="trigger-name">${label}</span>
                <platform-icon class="chevron" name="chevron-down" size="16"></platform-icon>
            </button>
            ${this.menuOpen ? html`
                <div class="menu" @click=${(e: Event) => e.stopPropagation()}>
                    ${boards.length === 0 ? html`
                        <div class="empty-label">${this.t('board_picker.empty')}</div>
                    ` : boards.map((board: WorktrackerBoard) => html`
                        <button
                            type="button"
                            class="item ${board.board_id === this.activeBoardId ? 'active' : ''}"
                            data-entry=${board.board_id}
                            ?data-remote-change=${this.changes.has(board.board_id ?? '')}
                            @click=${(e: Event) => this._selectBoard(board.board_id === undefined || board.board_id === null ? '' : String(board.board_id), e)}
                        >
                            <platform-icon name="list-check" size="16"></platform-icon>
                            <span>${board.name}</span>
                        </button>
                    `)}
                    <button type="button" class="item create" @click=${(e: Event) => this._requestCreate(e)}>
                        <platform-icon name="plus" size="16"></platform-icon>
                        <span>${this.t('board_picker.create')}</span>
                    </button>
                </div>
            ` : null}
        `;
    }
}

customElements.define('worktracker-board-picker', WorktrackerBoardPicker);
