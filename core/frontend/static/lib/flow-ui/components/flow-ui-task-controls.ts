/**
 * Общая кнопка задачи в панели и композере: кольцо «агент отвечает», при разрешённой отмене — стоп.
 * Событие ``task-cancel`` обрабатывает ``<platform-flow-ui>``.
 */

import { chromeIconButtonStyles } from './chrome-icon-button.styles.js';
import { LitElement, css, html, nothing } from 'lit';
import { flowUIText, resolveFlowUILocale } from '../utils/text.js';

export class FlowUITaskControls extends LitElement {
    declare composer: boolean;
    declare waiting: boolean;
    declare active: boolean;
    declare canCancel: boolean;
    declare cancelling: boolean;
    declare locale: string;

    static override properties = {
        composer: { type: Boolean },
        waiting: { type: Boolean },
        active: { type: Boolean },
        canCancel: { type: Boolean, attribute: 'can-cancel' },
        cancelling: { type: Boolean },
        locale: { type: String },
    };

    static override styles = [chromeIconButtonStyles, css`
        :host { display: contents; }
        .task-run-control { position: relative; transition: none; }
        .ring { position: absolute; inset: 5px; border-radius: 50%; border: 2px solid color-mix(in srgb, var(--flow-ui-accent) 22%, transparent); border-top-color: var(--flow-ui-accent); animation: spin .75s linear infinite; }
        .stop { position: relative; z-index: 1; width: 10px; height: 10px; border-radius: var(--flow-ui-radius-2xs); background: currentColor; }
        @keyframes spin { to { transform: rotate(360deg); } }
        @media (prefers-reduced-motion: reduce) { .ring { animation: none; } }
    `];

    constructor() {
        super();
        this.composer = false;
        this.waiting = false;
        this.active = false;
        this.canCancel = false;
        this.cancelling = false;
        this.locale = 'auto';
    }

    override render() {
        if (!this.active || (this.waiting && !this.canCancel)) return nothing;
        const locale = resolveFlowUILocale(this.locale);
        const stop = this.composer ? 'composer_stop' : 'stop_task';
        const label = flowUIText(locale, this.cancelling ? 'task_cancelling' : this.waiting ? 'cancel_waiting' : this.canCancel ? stop : 'task_running');
        return html`<button type="button" class="task-run-control chrome-icon-btn" part="control" ?disabled=${!this.canCancel || this.cancelling} aria-label=${label} title=${label} aria-busy=${this.waiting ? nothing : 'true'}
            @click=${() => this.dispatchEvent(new CustomEvent('task-cancel', { bubbles: true, composed: true }))}>
            ${this.waiting || this.composer ? nothing : html`<span class="ring" aria-hidden="true"></span>`}
            ${this.canCancel ? html`<span class="stop" aria-hidden="true"></span>` : nothing}
        </button>`;
    }
}

if (!customElements.get('flow-ui-task-controls')) customElements.define('flow-ui-task-controls', FlowUITaskControls);
