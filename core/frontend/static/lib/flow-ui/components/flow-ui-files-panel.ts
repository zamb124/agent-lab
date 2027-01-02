/**
 * Session files tray for Flow UI chrome (top-actions).
 * Opens a file from the active conversation through the shared CORE viewer.
 * Thumbnails use core file-type icons — never authenticated download URLs as <img>.
 */

import { ChangedEntries } from '../../platform-element/change-highlight.js';
import { changeStyles } from '../../styles/shared/records.styles.js';
import { sessionFileKey } from '../runtime/conversation.js';
import { chromeIconButtonStyles } from './chrome-icon-button.styles.js';
import { LitElement, css, html, nothing } from 'lit';
import type { FlowUiRecord } from '../runtime/flow-ui-store.js';
import { fileContent } from '../blocks/data.js';
import { fileStyles } from '../blocks/block.styles.js';
import { flowUIText, resolveFlowUILocale } from '../utils/text.js';
import { openSessionFile } from '../../utils/open-platform-file.js';
import { dismissOnOutsidePress } from './platform-flow-ui-helpers.js';
import { flowUIGlyph } from '../utils/glyph.js';

export class FlowUIFilesPanel extends LitElement {
    declare currentId?: string | null;
    private readonly changes = new ChangedEntries(this);
    declare sessionKey: string;
    declare drawer: boolean;
    declare updating: boolean;
    declare files: FlowUiRecord[];
    declare locale: string;
    declare platformUiOrigin: string;
    declare _expanded: boolean;

    static override properties = {
        currentId: { attribute: false },
        sessionKey: { attribute: false },
        drawer: { type: Boolean, reflect: true },
        updating: { type: Boolean },
        files: { attribute: false },
        locale: { type: String },
        platformUiOrigin: { type: String, attribute: 'platform-ui-origin' },
        _expanded: { state: true },
    };

    static override styles = [chromeIconButtonStyles, fileStyles, css`
        :host([hidden]) { display: none; }
        :host { --change-accent: var(--flow-ui-accent); display: block; position: relative; z-index: 1; pointer-events: auto; }
        /* In a narrow drawer the positioned topbar owns the available width. */
        :host([drawer]) { position: static; }
        :host([drawer]) .tray {
            inset-inline: auto var(--flow-ui-space-2);
            width: min(320px, calc(100% - 2 * var(--flow-ui-space-2)));
        }
        .widget { display: flex; flex-direction: column; align-items: flex-end; }
        @media (max-width: 520px) {
            .widget .tray {
                --tray-bottom: max(14px, env(safe-area-inset-bottom));
                position: fixed; inset: auto 14px var(--tray-bottom); width: auto;
                max-height: min(360px, calc(100dvh - var(--tray-bottom) - max(68px, env(safe-area-inset-top))));
            }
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
        header { display: flex; justify-content: space-between; align-items: center; padding-inline-start: var(--flow-ui-space-2); font-weight: 600; }
        .trigger[data-remote-change] { border-radius: var(--flow-ui-radius-full); }
        .file-row { width: 100%; padding: var(--flow-ui-space-2); }
    `, changeStyles];

    constructor() {
        super();
        this.sessionKey = '';
        this.drawer = false;
        this.updating = false;
        this.files = [];
        this.locale = 'ru';
        this.platformUiOrigin = '';
        this._expanded = false;
        dismissOnOutsidePress(this, () => this._expanded, () => { this._expanded = false; });
    }

    private _close() {
        this._expanded = false;
        const trigger = this.renderRoot.querySelector<HTMLButtonElement>('.trigger');
        trigger?.focus({ preventScroll: true });
        return trigger;
    }

    protected override willUpdate(changed: Map<PropertyKey, unknown>) {
        if (changed.has('sessionKey') || !this.files.length) this._expanded = false;
        if (changed.has('sessionKey') || (!this._expanded && changed.get('_expanded') === true)) {
            this.changes.clear();
        } else if (this.updating || !this.files.length) {
            // A turn may temporarily clear state.files while the server projects its next snapshot.
            return;
        }
        this.changes.observe(this.sessionKey, this.files, sessionFileKey, file =>
            JSON.stringify([file.original_name ?? file.filename, file.checksum, file.file_size]));
    }

    protected override updated() {
        if (this._expanded) {
            const rows = this.renderRoot.querySelectorAll<HTMLElement>('.file-row');
            this.changes.revealOnce(key => rows[this.files.findIndex(file => sessionFileKey(file) === key)]);
        }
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
            <button type="button" class="trigger chrome-icon-btn"
                ?data-remote-change=${this.files.some(file => this.changes.has(sessionFileKey(file)))}
                aria-expanded=${this._expanded} title=${label} aria-label=${label}
                @click=${(event: MouseEvent) => {
                    if (event.currentTarget instanceof HTMLElement) event.currentTarget.focus({ preventScroll: true });
                    this._expanded = !this._expanded;
                }}>${flowUIGlyph('paperclip', 18, this.platformUiOrigin)}</button>
            ${this._expanded ? html`<div class="tray" role="group" aria-label=${label}>
                <header>${label}<button class="chrome-icon-btn" type="button" aria-label=${flowUIText(locale, 'close_aria')}
                    @click=${this._close}>${flowUIGlyph('close', 16, this.platformUiOrigin)}</button></header>
                ${this.files.map(file => {
                    const name = [file.original_name, file.filename].find((v): v is string => typeof v === 'string' && !!v.trim());
                    const title = name?.trim() ?? flowUIText(locale, 'file_untitled');
                    const active = this.currentId && file.file_id === this.currentId;
                    return html`<button type="button" class="file-row fu-file"
                        data-file-id=${typeof file.file_id === 'string' ? file.file_id : nothing}
                        ?data-remote-change=${this.changes.has(sessionFileKey(file))} title=${title} aria-current=${active ? 'true' : nothing}
                        @click=${() => {
                            const trigger = this._close();
                            if (trigger) openSessionFile(trigger, file, 'flow_ui_files_panel');
                        }}>${fileContent(file, title, this.platformUiOrigin)}${active ? flowUIGlyph('check', 17, this.platformUiOrigin) : nothing}</button>`;
                })}
            </div>` : nothing}
        </div>`;
    }
}

if (!customElements.get('flow-ui-files-panel')) customElements.define('flow-ui-files-panel', FlowUIFilesPanel);
