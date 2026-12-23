import { LitElement, css } from 'lit';
import { renderEmbed } from './platform-flow-ui-embed.js';
import { trackEmbedViewport } from './embed-viewport.js';

/**
 * Full-viewport embed host for EmbedConfig.presentation=page.
 * Same platform-flow-ui runtime as drawer; no FAB / floating panel.
 */
export class FlowUIPageHost extends LitElement {
    declare config: Record<string, unknown>;

    static override properties = {
        config: { attribute: false },
    };

    static override styles = css`
        :host {
            position: fixed;
            inset: 0;
            z-index: 2147483000;
            display: block;
            width: 100vw;
            top: var(--embed-top, 0px);
            height: var(--embed-height, 100dvh);
            background: var(--flow-ui-page-background, var(--bg-primary));
            overscroll-behavior: contain;
        }
        platform-flow-ui {
            display: block;
            width: 100%;
            height: 100%;
            min-height: 100%;
        }
    `;

    constructor() {
        super();
        trackEmbedViewport(this);
        this.config = {};
    }

    override render() {
        return renderEmbed(this).chat;
    }
}

if (!customElements.get('flow-ui-page-host')) {
    customElements.define('flow-ui-page-host', FlowUIPageHost);
}
