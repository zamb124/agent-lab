/**
 * platform-file-row — строка файла или каталога для табличного file manager.
 *
 * Presentational: icon, title, meta-колонки, optional checkbox и slot actions.
 * action: open — выбор, browse — выбор и открытие, preview — только просмотр.
 * Каталог: `itemKind=catalog`, цветная folder file-icon, обязательный `sizeLabel`.
 */

import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { fileTableLayout } from '../styles/shared/file-table.styles.js';
import { PlatformElement } from '../platform-element/index.js';
import { fileEntryProperties, fileEntryStyles, FileEntry, type FileAction } from './file-entry.js';
import './platform-icon.js';
import './platform-user-chip.js';

function checkboxChecked(event: Event): boolean {
    const target = event.composedPath()[0];
    if (!(target instanceof HTMLInputElement)) {
        throw new Error('platform-file-row: checkbox target must be an input');
    }
    return target.checked;
}

export class PlatformFileRow extends PlatformElement {
    static override properties: PropertyDeclarations = {
        ...fileEntryProperties,
        authorUserId: { type: String, attribute: 'author-user-id' },
        authorName: { type: String, attribute: 'author-name' },
        selectable: { type: Boolean, reflect: true },
        draggable: { type: Boolean, reflect: true },
    };
    private readonly entry = new FileEntry(this);
    declare action: FileAction;
    declare fileName: string;
    declare mimeType: string;
    declare fileSize: number;
    declare sizeLabel: string;
    declare dateLabel: string;
    declare retentionLabel: string;
    declare typeLabel: string;
    declare authorUserId: string;
    declare authorName: string;
    declare selected: boolean;
    declare selectable: boolean;
    declare draggable: boolean;
    declare dropTarget: boolean;
    declare itemKind: string;
    declare itemKey: string;
    declare indexStatus: string;
    declare indexStatusLabel: string;
    declare hintIcon: string;
    declare hintIconLabel: string;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        fileEntryStyles,
        fileTableLayout,
        css`
            :host {
                container: file-list / inline-size;
                display: block;
            }
            .row {
                min-height: var(--documents-explorer-table-row-height);
                border-bottom: 1px solid var(--glass-border-subtle);
                background: transparent;
            }
            :host([selected]) .row {
                background: var(--documents-selected-bg);
            }
            :host([drop-target]) .row {
                background: var(--documents-selected-bg);
                box-shadow: inset 0 0 0 1px var(--accent);
            }
            .cell {
                min-width: 0;
                font-size: var(--text-sm);
                color: var(--text-secondary);
            }
            .cell-title {
                display: inline-flex;
                align-items: center;
                gap: var(--space-2);
                font-size: var(--text-base);
                font-weight: 600;
                color: var(--text-primary);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .cell-title-text {
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .index-status,
            .hint-icon {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                flex-shrink: 0;
                width: 1.25rem;
                height: 1.25rem;
                color: var(--text-tertiary);
            }
            .cell-meta {
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .actions {
                display: flex;
                justify-content: flex-end;
            }
        `,
    ];

    constructor() {
        super();
        this.fileName = '';
        this.mimeType = '';
        this.fileSize = 0;
        this.sizeLabel = '';
        this.dateLabel = '';
        this.retentionLabel = '';
        this.typeLabel = '';
        this.authorUserId = '';
        this.authorName = '';
        this.selected = false;
        this.selectable = false;
        this.draggable = false;
        this.dropTarget = false;
        this.itemKind = 'file';
        this.action = 'open';
        this.itemKey = '';
        this.indexStatus = '';
        this.indexStatusLabel = '';
        this.hintIcon = '';
        this.hintIconLabel = '';
    }

    _onCheckboxChange(e: Event) {
        const checked = checkboxChecked(e);
        this.emit('select-toggle', { itemKey: this.itemKey, selected: checked });
    }

    _onDragStart(e: DragEvent) {
        if (!this.draggable) {
            return;
        }
        this.emit('row-dragstart', { itemKey: this.itemKey, nativeEvent: e });
    }

    override render(): TemplateResult {
        const iconKey = this.entry.icon;
        return html`
            <div
                class="row file-entry"
                role="row"
                .draggable=${this.draggable}
                @dragstart=${this._onDragStart}
                @dragover=${this.entry.drag}
                @dragleave=${this.entry.drag}
                @drop=${this.entry.drag}
                @click=${this.entry.click}
                @dblclick=${this.entry.activate}
            >
                <div class="cell checkbox-wrap" role="cell">
                    ${this.selectable ? html`
                        <label class="file-select">
                            <input type="checkbox"
                                .checked=${this.selected}
                                @change=${this._onCheckboxChange}
                                aria-label=${this.fileName}
                            />
                        </label>
                    ` : ''}
                </div>
                <div class="cell cell-title" role="cell">
                    <platform-icon file-icon name=${iconKey} size="20"></platform-icon>
                    ${this.entry.title('cell-title-text')}
                    ${this.entry.badges(14)}
                </div>
                <div class="cell cell-meta cell-hide-mobile" role="cell">${this.entry.size}</div>
                <div class="cell cell-meta cell-hide-mobile" role="cell">${this.dateLabel}</div>
                <div class="cell cell-meta cell-hide-mobile" role="cell">${this.retentionLabel}</div>
                <div class="cell cell-meta cell-hide-mobile" role="cell">
                    ${this.authorUserId
                        ? html`<platform-user-chip user-id=${this.authorUserId}></platform-user-chip>`
                        : html`<span>${this.authorName}</span>`}
                </div>
                <div class="cell cell-meta cell-hide-mobile" role="cell">${this.typeLabel}</div>
                <div class="cell actions" role="cell" @click=${(e: Event) => e.stopPropagation()}>
                    <slot name="actions"></slot>
                </div>
            </div>
        `;
    }
}

customElements.define('platform-file-row', PlatformFileRow);
