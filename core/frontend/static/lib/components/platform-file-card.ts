/**
 * platform-file-card — карточка файла или каталога для grid view file manager.
 * action: open — выбор, browse — выбор и открытие, preview — только просмотр.
 * Каталог: `itemKind=catalog`, цветная folder file-icon, обязательный `sizeLabel`.
 */

import { html, css, nothing } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { fileSelectionStyles } from '../styles/shared/file-table.styles.js';
import { PlatformElement } from '../platform-element/index.js';
import { fileEntryProperties, fileEntryStyles, FileEntry, type FileAction } from './file-entry.js';
import './platform-icon.js';

export class PlatformFileCard extends PlatformElement {
    static override properties: PropertyDeclarations = {
        ...fileEntryProperties,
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
    declare selected: boolean;
    declare selectable: boolean;
    declare checked: boolean;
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
        fileSelectionStyles,
        css`
            :host {
                display: grid;
                min-width: 0;
            }
            .card {
                min-width: 0;
                position: relative;
                display: flex;
                flex-direction: column;
                gap: var(--space-2);
                padding: var(--space-4);
                min-height: 9rem;
                background: var(--glass-solid-subtle);
                border: 1px solid var(--glass-border-subtle);
                border-radius: var(--radius-xl);
            }
            :host(:not([action='preview'])) .card {
                box-shadow: var(--platform-btn-edge);
            }
            .card-head {
                display: flex;
                gap: var(--space-1);
                align-items: center;
                flex-wrap: wrap;
            }
            .checkbox-wrap { margin-inline-start: auto; }
            .checkbox-wrap .file-select { min-width: var(--control-height-compact); }
            @media (pointer: coarse), (hover: none) {
                .checkbox-wrap .file-select { min-width: var(--control-min-tap-target); }
                :host([selectable]) .card { padding: var(--space-3); }
            }
            :host([selected]) .card {
                border-color: var(--accent);
                background: var(--documents-selected-bg);
            }
            :host([drop-target]) .card {
                border-color: var(--accent);
                background: var(--documents-selected-bg);
                box-shadow: var(--glass-shadow-medium);
            }
            .icon-wrap {
                width: 2.5rem;
                height: 2.5rem;
                display: flex;
                align-items: center;
                justify-content: center;
                position: relative;
            }
            .index-status,
            .hint-icon {
                position: absolute;
                right: -0.25rem;
                bottom: -0.25rem;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 1.125rem;
                height: 1.125rem;
                border-radius: var(--radius-full);
                background: var(--glass-solid-strong);
                box-shadow: var(--glass-shadow-subtle);
                color: var(--text-tertiary);
            }
            .hint-icon:has(+ .index-status) { right: auto; left: -0.25rem; }
            .card .title {
                font-size: var(--text-base);
                font-weight: 600;
                color: var(--text-primary);
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .meta {
                font-size: var(--text-xs);
                color: var(--text-tertiary);
                line-height: 1.4;
            }
            .actions { display: flex; }
            .meta { overflow-wrap: anywhere; }
            :host([action='preview']) .card {
                display: grid;
                min-height: 0;
                background: var(--glass-solid-medium);
                box-shadow: var(--glass-shadow-subtle);
                grid-template-columns: auto minmax(0, 1fr) auto;
                align-items: center;
                column-gap: var(--space-3);
                row-gap: var(--space-1);
                padding: var(--space-3);
            }
            :host([action='preview']) .card-head { display: contents; }
            :host([action='preview']) .checkbox-wrap { display: none; }
            :host([action='preview']) .icon-wrap { grid-area: 1 / 1 / 3; }
            :host([action='preview']) .actions { grid-area: 1 / 3 / 3; }
            :host([action='preview']) :is(.title, .meta) { grid-column: 2; }
            ::slotted([slot='status']) { grid-column: 1 / -1; }
            :host([action='preview']) .title {
                white-space: normal;
                overflow-wrap: anywhere;
                display: -webkit-box;
                -webkit-box-orient: vertical;
                -webkit-line-clamp: 2;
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
        this.selected = false;
        this.selectable = false;
        this.checked = false;
        this.dropTarget = false;
        this.itemKind = 'file';
        this.action = 'open';
        this.itemKey = '';
        this.indexStatus = '';
        this.indexStatusLabel = '';
        this.hintIcon = '';
        this.hintIconLabel = '';
    }

    override render(): TemplateResult {
        const iconKey = this.entry.icon;
        const catalog = this.entry.catalog;
        const meta = catalog ? this.typeLabel : this.dateLabel;
        return html`
            <div
                class="card file-entry"
                @click=${this.entry.click}
                @dblclick=${this.entry.activate}
                @dragover=${this.entry.drag}
                @dragleave=${this.entry.drag}
                @drop=${this.entry.drag}
            >
                <div class="card-head">
                    <div class="icon-wrap">
                        <platform-icon file-icon name=${iconKey} size="32"></platform-icon>
                        ${this.entry.badges(12)}
                    </div>
                    <div class="checkbox-wrap">${this.entry.checkbox()}</div>
                    <div class="actions"><slot name="actions"></slot></div>
                </div>
                ${this.entry.title('title')}
                <div class="meta"><slot name="metadata">${this.entry.size}${meta ? ` · ${meta}` : nothing}</slot></div>
                ${!catalog && this.retentionLabel
                    ? html`<div class="meta">${this.retentionLabel}</div>`
                    : nothing}
                ${this.action === 'preview' ? html`<slot name="status"></slot>` : nothing}
                ${!catalog && this.typeLabel
                    ? html`<div class="meta">${this.typeLabel}</div>`
                    : nothing}
            </div>
        `;
    }
}

customElements.define('platform-file-card', PlatformFileCard);
