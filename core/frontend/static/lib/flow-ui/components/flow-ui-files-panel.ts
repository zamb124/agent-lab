/**
 * Session files tray for Flow UI chrome (top-actions).
 * Opens a file from the active conversation through the shared CORE viewer.
 * Thumbnails use core file-type icons — never authenticated download URLs as <img>.
 */

import { LitElement, css, html, nothing } from 'lit';
import type { FlowUiRecord } from '../runtime/flow-ui-store.js';
import { formatFileSize } from '../../utils/format-file-size.js';
import { resolveFileIconBasename, resolveFileIconKey } from '../../utils/file-icons.js';
import { flowUIText, resolveFlowUILocale } from '../utils/text.js';
import { openSessionFile } from '../../utils/open-platform-file.js';
import { flowUIGlyph } from '../utils/glyph.js';
import { platformStaticSrc } from '../shell/brand-logo.js';

function fileLabel(file: FlowUiRecord): string {
    if (!file || typeof file !== 'object') {
        throw new Error('flow-ui-files-panel: file object required');
    }
    for (const candidate of [file.original_name, file.filename, file.file_id]) {
        if (typeof candidate === 'string' && candidate.trim()) return candidate.trim();
    }
    throw new Error('flow-ui-files-panel: FileRef missing original_name/filename/file_id');
}

export class FlowUIFilesPanel extends LitElement {
    declare files: FlowUiRecord[];
    declare locale: string;
    declare platformUiOrigin: string;
    declare _expanded: boolean;

    static override properties = {
        files: { attribute: false },
        locale: { type: String },
        platformUiOrigin: { type: String, attribute: 'platform-ui-origin' },
        _expanded: { state: true },
    };

    static override styles = css`
        :host { display: block; position: relative; z-index: 1; pointer-events: auto; }
        .widget { display: flex; flex-direction: column; align-items: flex-end; }
        button {
            display: flex; align-items: center; gap: var(--flow-ui-space-2);
            border: 1px solid var(--flow-ui-border);
            background: var(--flow-ui-surface);
            color: var(--flow-ui-text);
            cursor: pointer; font: inherit; font-size: var(--flow-ui-font-size-sm);
        }
        button:hover {
            background: var(--flow-ui-surface-hover);
            border-color: color-mix(in srgb, var(--flow-ui-accent) 45%, var(--flow-ui-border));
        }
        button:focus-visible { outline: 2px solid var(--flow-ui-accent); outline-offset: 2px; }
        .trigger {
            min-height: 36px; padding-inline: var(--flow-ui-space-3);
            border-radius: var(--flow-ui-radius-full);
            background: var(--flow-ui-panel-strong);
            box-shadow: var(--flow-ui-panel-shadow);
            font-weight: 600;
        }
        .tray {
            box-sizing: border-box;
            position: absolute; inset-block-start: calc(100% + var(--flow-ui-space-2)); inset-inline-end: 0; z-index: 10;
            width: min(320px, calc(100vw - 28px)); max-height: min(360px, 50vh);
            overflow: auto; display: grid; gap: var(--flow-ui-space-2);
            padding: var(--flow-ui-space-2);
            border: 1px solid var(--flow-ui-border-strong);
            border-radius: var(--flow-ui-radius-xl);
            background: var(--flow-ui-panel-strong);
            box-shadow: var(--flow-ui-panel-shadow);
        }
        .file-row {
            min-width: 0; min-height: 44px; width: 100%;
            justify-content: space-between; text-align: start; font-weight: 500;
            padding: var(--flow-ui-space-2) var(--flow-ui-space-3);
            border-radius: var(--flow-ui-radius-lg);
        }
        .file-meta { min-width: 0; display: grid; gap: var(--flow-ui-space-1); }
        .file-name {
            overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
            color: var(--flow-ui-heading);
        }
        .file-size { font-size: var(--flow-ui-font-size-xs); }
        .file-size, .count, .thumb { color: var(--flow-ui-muted); }
        .thumb {
            width: 34px; height: 34px; flex-shrink: 0;
            border-radius: var(--flow-ui-radius-md);
            display: grid; place-items: center;
            background: var(--flow-ui-surface-subtle);
        }
    `;

    constructor() {
        super();
        this.files = [];
        this.locale = 'ru';
        this.platformUiOrigin = '';
        this._expanded = false;
    }

    _locale() {
        return resolveFlowUILocale(this.locale);
    }

    private _toggle(event?: Event) {
        event?.stopPropagation?.();
        this._expanded = !this._expanded;
    }

    private _open(file: FlowUiRecord, event?: Event) {
        event?.stopPropagation?.();
        openSessionFile(this, file, 'flow_ui_files_panel');
        this._expanded = false;
    }

    private _renderFile(file: FlowUiRecord) {
        const name = fileLabel(file);
        const size = typeof file.file_size === 'number' ? file.file_size : NaN;
        const iconKey = resolveFileIconKey(name, typeof file.content_type === 'string' ? file.content_type : '');
        return html`
            <button
                type="button"
                class="file-row"
                title=${name}
                @click=${(event: Event) => this._open(file, event)}
            >
                <span class="file-meta">
                    <span class="file-name">${name}</span>
                    ${Number.isFinite(size) && size > 0
                        ? html`<span class="file-size">${formatFileSize(size)}</span>`
                        : nothing}
                </span>
                <span class="thumb">
                    <img width="20" height="20" alt="" src=${platformStaticSrc(this.platformUiOrigin,
                        `/static/core/assets/icons/files_icons/${resolveFileIconBasename(iconKey)}.svg`)}>
                </span>
            </button>
        `;
    }

    override render() {
        const files = this.files;
        if (files.length === 0) return nothing;
        const locale = this._locale();
        return html`
            <div class="widget" @click=${(event: Event) => event.stopPropagation()}>
                <button
                    type="button"
                    class="trigger"
                    aria-expanded=${this._expanded ? 'true' : 'false'}
                    aria-label=${flowUIText(locale, 'session_files_panel', { count: String(files.length) })}
                    @click=${(event: Event) => this._toggle(event)}
                >
                    ${flowUIGlyph('paperclip', 16, this.platformUiOrigin)}
                    <span>${flowUIText(locale, 'session_files')}
                        <span class="count">${files.length}</span>
                    </span>
                    ${flowUIGlyph(this._expanded ? 'chevron-up' : 'chevron-down', 14, this.platformUiOrigin)}
                </button>
                ${this._expanded
                    ? html`<div class="tray" role="list">${files.map((file) => this._renderFile(file))}</div>`
                    : nothing}
            </div>
        `;
    }
}

if (!customElements.get('flow-ui-files-panel')) {
    customElements.define('flow-ui-files-panel', FlowUIFilesPanel);
}
