/**
 * Session files tray for Flow UI chrome (top-actions).
 * Opens a file from the active conversation through the shared CORE viewer.
 * Thumbnails use core file-type icons — never authenticated download URLs as <img>.
 */

import { chromeIconButtonStyles } from './chrome-icon-button.styles.js';
import { LitElement, css, html, nothing } from 'lit';
import type { FlowUiRecord } from '../runtime/flow-ui-store.js';
import { fileContent } from '../blocks/data.js';
import { fileStyles } from '../blocks/block.styles.js';
import { flowUIText, resolveFlowUILocale } from '../utils/text.js';
import { openSessionFile } from '../../utils/open-platform-file.js';
import { flowUIGlyph } from '../utils/glyph.js';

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

    static override styles = [chromeIconButtonStyles, fileStyles, css`
        :host { display: block; position: relative; z-index: 1; pointer-events: auto; }
        .widget { display: flex; flex-direction: column; align-items: flex-end; }
        @media (max-width: 520px) {
            .widget .tray { position: fixed; inset: auto 14px max(14px, env(safe-area-inset-bottom)); width: auto; }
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
        .file-row { width: 100%; padding: var(--flow-ui-space-2); }
        .file-row .thumb { width: 34px; height: 36px; }
    `];

    constructor() {
        super();
        this.files = [];
        this.locale = 'ru';
        this.platformUiOrigin = '';
        this._expanded = false;
    }

    private readonly _outside = (event: Event) => {
        if (this._expanded && !event.composedPath().includes(this)) this._expanded = false;
    };

    override connectedCallback() {
        super.connectedCallback();
        document.addEventListener('pointerdown', this._outside, true);
    }

    override disconnectedCallback() {
        document.removeEventListener('pointerdown', this._outside, true);
        super.disconnectedCallback();
    }

    private _close() {
        this._expanded = false;
        const trigger = this.renderRoot.querySelector<HTMLButtonElement>('.trigger');
        trigger?.focus({ preventScroll: true });
        return trigger;
    }

    override render() {
        if (!this.files.length) return nothing;
        const locale = resolveFlowUILocale(this.locale);
        const label = flowUIText(locale, 'session_files_panel', { count: String(this.files.length) });
        return html`<div class="widget" @click=${(event: Event) => event.stopPropagation()}
            @focusout=${(event: FocusEvent) => {
                if (event.relatedTarget instanceof Node && !this.renderRoot.contains(event.relatedTarget)) this._expanded = false;
            }}
            @keydown=${(event: KeyboardEvent) => {
                if (event.key !== 'Escape' || !this._expanded) return;
                event.preventDefault();
                this._close();
            }}>
            <button type="button" class="trigger chrome-icon-btn" aria-expanded=${this._expanded} title=${label} aria-label=${label}
                @click=${(event: MouseEvent) => {
                    if (event.currentTarget instanceof HTMLElement) event.currentTarget.focus({ preventScroll: true });
                    this._expanded = !this._expanded;
                }}>${flowUIGlyph('paperclip', 18, this.platformUiOrigin)}</button>
            ${this._expanded ? html`<div class="tray" role="group" aria-label=${label}>
                ${this.files.map(file => {
                    const name = [file.original_name, file.filename].find((v): v is string => typeof v === 'string' && !!v.trim());
                    const title = name?.trim() ?? flowUIText(locale, 'file_untitled');
                    return html`<button type="button" class="file-row fu-file" title=${title}
                        @click=${() => {
                            const trigger = this._close();
                            if (trigger) openSessionFile(trigger, file, 'flow_ui_files_panel');
                        }}>${fileContent(file, title, this.platformUiOrigin)}</button>`;
                })}
            </div>` : nothing}
        </div>`;
    }
}

if (!customElements.get('flow-ui-files-panel')) customElements.define('flow-ui-files-panel', FlowUIFilesPanel);
