/**
 * platform-document-image-viewer — Lit viewer для image handler (без iframe).
 */
import { keyed } from 'lit/directives/keyed.js';
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { documentLabel } from './document-viewer-labels.js';

export class PlatformDocumentImageViewer extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        streamUrl: { type: String, attribute: 'stream-url' },
        originalName: { type: String, attribute: 'original-name' },
    };

    declare streamUrl: string;
    declare originalName: string;

    private _failed = false;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        css`
            :host {
                display: flex;
                flex: 1;
                min-width: 0;
                min-height: 0;
                height: 100%;
                align-items: center;
                justify-content: center;
                background: #0f172a;
            }
            img {
                max-width: 100%;
                max-height: 100%;
                object-fit: contain;
            }
            .state {
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
        `,
    ];

    constructor() {
        super();
        this.streamUrl = '';
        this.originalName = '';
    }

    protected override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (changed.has('streamUrl')) this._failed = false;
    }

    private _onError(event: Event): void {
        if (event.target !== this.renderRoot.querySelector('img')) return;
        this._failed = true;
        this.requestUpdate();
    }

    override render(): TemplateResult {
        const streamUrl = this.streamUrl;
        if (typeof streamUrl !== 'string' || streamUrl.length === 0) {
            return html`<div class="state">${documentLabel(this, 'missing_stream_url')}</div>`;
        }
        if (this._failed) {
            return html`<div class="state">${documentLabel(this, 'load_failed', { status: 'image' })}</div>`;
        }
        return html`${keyed(streamUrl, html`
            <img
                src=${streamUrl}
                alt=${this.originalName}
                @error=${this._onError}
            />
        `)}`;
    }
}

customElements.define('platform-document-image-viewer', PlatformDocumentImageViewer);
