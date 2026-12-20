import { css, html } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { formatDurationMs } from '../utils/format-duration.js';

/** A local clock. The parent, including any video tiles, stays out of the tick loop. */
export class PlatformElapsedTime extends PlatformElement {
    static override properties = { startedAt: { attribute: false } };
    static override styles = [PlatformElement.styles, css`
        :host { display: inline-block; font-variant-numeric: tabular-nums; }
    `];

    declare startedAt: number;
    private timer: number | undefined;

    constructor() {
        super();
        this.startedAt = Date.now();
    }

    override connectedCallback(): void {
        super.connectedCallback();
        this.useDomEvent(document, 'visibilitychange', () => {
            if (document.hidden) this.stop();
            else this.requestUpdate();
        });
        this.requestUpdate();
    }

    override disconnectedCallback(): void {
        this.stop();
        super.disconnectedCallback();
    }

    private stop(): void {
        window.clearTimeout(this.timer);
        this.timer = undefined;
    }

    override updated(): void {
        this.stop();
        if (document.hidden || !this.isConnected) return;
        const elapsed = Math.max(0, Date.now() - this.startedAt);
        this.timer = window.setTimeout(() => this.requestUpdate(), 1000 - elapsed % 1000);
    }

    override render() {
        return html`${formatDurationMs(Date.now() - this.startedAt)}`;
    }
}

customElements.define('platform-elapsed-time', PlatformElapsedTime);
