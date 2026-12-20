/**
 * platform-file-table — таблица файлов с заголовком колонок и sortable headers.
 */

import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';
import { fileTableLayout } from '../styles/shared/file-table.styles.js';
import { PlatformElement } from '../platform-element/index.js';
import './platform-icon.js';

export interface FileTableColumn {
    key?: string;
    label?: string;
    sortable?: boolean;
    hideMobile?: boolean;
}

export class PlatformFileTable extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        columns: { type: Array },
        sortKey: { type: String, attribute: 'sort-key' },
        sortDir: { type: String, attribute: 'sort-dir' },
        selectable: { type: Boolean, reflect: true },
        someSelected: { type: Boolean, attribute: 'some-selected' },
        allSelected: { type: Boolean, attribute: 'all-selected' },
        ariaLabel: { type: String, attribute: 'aria-label' },
    };

    declare columns: FileTableColumn[];
    declare sortKey: string;
    declare sortDir: string;
    declare selectable: boolean;
    declare someSelected: boolean;
    declare allSelected: boolean;
    declare ariaLabel: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        fileTableLayout,
        surfaceActionStyles,
        css`
            :host {
                display: flex;
                flex-direction: column;
                flex: 1;
                min-width: 0;
                min-height: 0;
            }
            .table-wrap {
                container: file-list / inline-size;
                display: flex;
                flex-direction: column;
                flex: 1;
                min-height: 0;
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-lg);
                overflow: visible;
                background: var(--glass-solid-subtle);
            }
            .head-row {
                min-height: 2.5rem;
                background: var(--glass-solid-medium);
                border-bottom: 1px solid var(--glass-border-medium);
            }
            .head-cell {
                font-size: var(--text-xs);
                font-weight: var(--font-semibold);
                color: var(--text-tertiary);
                text-align: left;
                text-transform: uppercase;
                letter-spacing: var(--tracking-wide);
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .sort-command {
                display: flex;
                align-items: center;
                width: 100%;
                min-height: var(--control-height-compact);
                padding: 0;
                background: transparent;
                border: 0;
                border-radius: var(--radius-sm);
                color: inherit;
                font: inherit;
                text-transform: inherit;
                letter-spacing: inherit;
                cursor: pointer;
                transition: var(--motion-transition-colors);
            }
            .sort-command span {
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .head-cell .sort-icon {
                margin-left: var(--space-1);
                vertical-align: middle;
                opacity: 0.5;
            }
            .head-cell.sorted .sort-icon {
                opacity: 1;
                color: var(--accent);
            }
            .body {
                display: block;
                flex: 1;
                min-width: 0;
                min-height: 0;
            }
        `,
    ];

    constructor() {
        super();
        this.columns = [];
        this.sortKey = 'updated_at';
        this.sortDir = 'desc';
        this.selectable = false;
        this.someSelected = false;
        this.allSelected = false;
        this.ariaLabel = '';
    }

    _onSort(key: unknown): void {
        if (typeof key !== 'string' || key.length === 0) {
            return;
        }
        let nextDir = 'asc';
        if (this.sortKey === key && this.sortDir === 'asc') {
            nextDir = 'desc';
        }
        this.emit('sort-change', { sortKey: key, sortDir: nextDir });
    }

    _onSelectAll(e: Event): void {
        const target = e.target;
        if (!(target instanceof HTMLInputElement)) {
            throw new Error('platform-file-table: select-all target must be an input');
        }
        this.emit('select-all-toggle', { selected: target.checked });
    }

    _renderHeaderCell(col: FileTableColumn): TemplateResult {
        const sortable = col.sortable === true && typeof col.key === 'string' && col.key.trim().length > 0;
        const sorted = sortable && this.sortKey === col.key;
        const hideMobile = col.hideMobile === true ? 'cell-hide-mobile' : '';
        if (!sortable) {
            return html`
                <div class="head-cell ${hideMobile}" role="columnheader">${col.label}</div>
            `;
        }
        const icon = sorted
            ? (this.sortDir === 'asc' ? 'chevron-up' : 'chevron-down')
            : 'chevron-down';
        return html`
            <div
                class="head-cell sortable ${sorted ? 'sorted' : ''} ${hideMobile}"
                role="columnheader"
                aria-sort=${sorted ? (this.sortDir === 'asc' ? 'ascending' : 'descending') : nothing}
            >
                <button class="sort-command surface-action" type="button" @click=${() => this._onSort(col.key)}>
                    <span>${col.label}</span>
                    <platform-icon class="sort-icon" name=${icon} size="12" aria-hidden="true"></platform-icon>
                </button>
            </div>
        `;
    }

    override render(): TemplateResult {
        const cols = Array.isArray(this.columns) ? this.columns : [];
        return html`
            <div class="table-wrap" role="table" aria-label=${this.ariaLabel}>
                <div class="head-row" role="row">
                    <div class="head-cell checkbox-col" role="columnheader">
                        ${this.selectable ? html`
                            <label class="file-select">
                                <input type="checkbox"
                                    .checked=${this.allSelected}
                                    .indeterminate=${this.someSelected && !this.allSelected}
                                    @change=${this._onSelectAll}
                                    aria-label=${this.t('file_table.select_all')}
                                />
                            </label>
                        ` : ''}
                    </div>
                    ${cols.map((col) => this._renderHeaderCell(col))}
                    <div class="head-cell actions-col cell-hide-mobile" role="columnheader"></div>
                </div>
                <div class="body" role="rowgroup">
                    <slot></slot>
                </div>
            </div>
        `;
    }
}

customElements.define('platform-file-table', PlatformFileTable);
