/** Общие данные и действия строки и плитки файла. Разметка колонок принадлежит виду. */
import { css, html, nothing } from 'lit';
import type { PlatformFileCard } from './platform-file-card.js';
import type { PlatformFileRow } from './platform-file-row.js';
import { resolveFileIconKey } from '../utils/file-icons.js';
import { formatFileSize } from '../utils/format-file-size.js';

export type FileAction = 'open' | 'browse' | 'preview';

export const fileEntryProperties = {
    action: { type: String, reflect: true },
    fileName: { type: String, attribute: 'file-name' },
    mimeType: { type: String, attribute: 'mime-type' },
    fileSize: { type: Number, attribute: 'file-size' },
    sizeLabel: { type: String, attribute: 'size-label' },
    dateLabel: { type: String, attribute: 'date-label' },
    retentionLabel: { type: String, attribute: 'retention-label' },
    typeLabel: { type: String, attribute: 'type-label' },
    selected: { type: Boolean, reflect: true },
    dropTarget: { type: Boolean, reflect: true, attribute: 'drop-target' },
    itemKind: { type: String, attribute: 'item-kind' },
    itemKey: { type: String, attribute: 'item-key' },
    indexStatus: { type: String, attribute: 'index-status' },
    indexStatusLabel: { type: String, attribute: 'index-status-label' },
    hintIcon: { type: String, attribute: 'hint-icon' },
    hintIconLabel: { type: String, attribute: 'hint-icon-label' },
};

export function ragIndexIcon(status: string): string | undefined {
    switch (status) {
        case 'ready': return 'check';
        case 'pending': return 'hourglass-top';
        case 'failed': return 'alert-triangle';
        case 'absent': return 'database';
        default: return undefined;
    }
}

export const fileEntryStyles = css`
    .file-entry { cursor: pointer; transition: var(--motion-transition-colors); }
    :host([action='preview']) .file-entry { cursor: default; }
    button.file-name {
        display: block;
        margin: 0;
        padding: 0;
        min-width: 0;
        background: transparent;
        border: 0;
        text-align: start;
        cursor: pointer;
        color: inherit;
        font: inherit;
    }
    .file-entry:has(.file-name:focus-visible) {
        outline: var(--focus-outline);
        outline-offset: -2px;
    }
    .file-name:focus-visible { outline: none; }
    @media (hover: hover) and (pointer: fine) {
        :host(:not([action='preview'])) .file-entry:hover:not(:has(:is(.actions, .checkbox-wrap, platform-user-chip, .hint-icon, .index-status):hover)) {
            background-color: var(--_entry-hover, var(--glass-solid-medium));
            border-color: var(--documents-selected-stroke);
        }
    }
    :host([selected]) .file-entry { --_entry-hover: var(--documents-selected-bg); }
    :host(:not([action='preview'])) .file-entry:active:not(:has(:is(.actions, .checkbox-wrap, platform-user-chip, .hint-icon, .index-status):active)) {
        box-shadow: var(--platform-btn-edge-pressed);
        background-image: linear-gradient(var(--glass-tint-strong), var(--glass-tint-strong));
        transition: none;
    }
    .index-status--ready { color: var(--success); }
    .index-status--pending { color: var(--warning); }
    .index-status--failed { color: var(--error); }
    .index-status--absent { color: var(--text-tertiary); }
`;

export class FileEntry {
    constructor(private readonly host: PlatformFileRow | PlatformFileCard) {}

    get catalog(): boolean {
        const kind = this.host.itemKind;
        if (!kind || kind === 'file') return false;
        if (kind === 'catalog') return true;
        throw new Error(`${this.host.localName}: itemKind must be file|catalog, got '${kind}'`);
    }

    get icon(): string {
        return this.catalog ? 'folder' : resolveFileIconKey(this.host.fileName, this.host.mimeType);
    }

    get size(): string {
        const { sizeLabel, fileSize } = this.host;
        if (!this.catalog) return typeof fileSize === 'number' && fileSize > 0 ? formatFileSize(fileSize) : '—';
        if (!sizeLabel) throw new Error(`${this.host.localName}: sizeLabel required for itemKind=catalog`);
        return sizeLabel;
    }

    private independent(event: Event): boolean {
        if (this.host.action === 'preview') return true;
        for (const node of event.composedPath()) {
            if (node === event.currentTarget) break;
            if (node instanceof Element && node.matches('.actions, .checkbox-wrap, platform-user-chip, .hint-icon, .index-status')) return true;
        }
        return false;
    }

    readonly click = (event: MouseEvent): void => {
        if (event.detail > 1 || this.independent(event)) return;
        this.host.emit('open', { itemKey: this.host.itemKey });
    };

    readonly activate = (event: MouseEvent): void => {
        if (this.host.action === 'browse' && !this.independent(event)) {
            this.host.emit('activate', { itemKey: this.host.itemKey });
        }
    };

    private readonly onKey = (event: KeyboardEvent): void => {
        if (event.key !== 'Enter' || event.isComposing || event.defaultPrevented) return;
        if (event.repeat) {
            event.preventDefault();
            return;
        }
        if (this.host.action !== 'browse') return;
        event.preventDefault();
        this.host.emit('activate', { itemKey: this.host.itemKey });
    };

    readonly drag = (event: DragEvent): void => {
        if (!this.catalog || this.host.action === 'preview') return;
        if (event.type === 'dragleave' && event.relatedTarget instanceof Node
            && event.currentTarget instanceof Element && event.currentTarget.contains(event.relatedTarget)) return;
        event.preventDefault();
        event.stopPropagation();
        const over = event.type === 'dragover';
        if (over && event.dataTransfer) event.dataTransfer.dropEffect = 'move';
        this.host.dropTarget = over;
        this.host.emit(`row-${event.type}`, { itemKey: this.host.itemKey, nativeEvent: event });
    };

    title(className: string) {
        const { action, fileName, selected } = this.host;
        if (action === 'preview') return html`<span class=${className} title=${fileName}>${fileName}</span>`;
        if (action !== 'open' && action !== 'browse') throw new Error(`Invalid file action: ${action}`);
        return html`<button type="button" class=${'file-name ' + className} title=${fileName}
            aria-pressed=${action === 'browse' ? String(selected) : nothing}
            @keydown=${this.onKey}>${fileName}</button>`;
    }

    badges(size: number) {
        const { hintIcon, hintIconLabel, indexStatus, indexStatusLabel } = this.host;
        const status = typeof indexStatus === 'string' ? indexStatus.trim() : '';
        const icon = ragIndexIcon(status);
        if (hintIcon && !hintIconLabel.trim()) throw new Error(`${this.host.localName}: hintIconLabel required when hintIcon is set`);
        const badge = (name: string, label: string, classes: string) => html`
            <span class=${classes} role="img" title=${label} aria-label=${label}>
                <platform-icon name=${name} size=${size} aria-hidden="true"></platform-icon>
            </span>`;
        return html`
            ${hintIcon ? badge(hintIcon, hintIconLabel, 'hint-icon') : nothing}
            ${icon ? badge(icon, indexStatusLabel, 'index-status index-status--' + status) : nothing}`;
    }
}
