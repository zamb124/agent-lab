/**
 * platform-document-media-viewer — Lit viewer для media handler (без iframe).
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { documentLabel } from './document-viewer-labels.js';

export class PlatformDocumentMediaViewer extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        suspended: { type: Boolean },
        streamUrl: { type: String, attribute: 'stream-url' },
        kind: { type: String },
        originalName: { type: String, attribute: 'original-name' },
    };

    declare suspended: boolean;
    declare streamUrl: string;
    declare kind: string;
    declare originalName: string;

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
                background: #000;
            }
            video {
                width: 100%;
                height: 100%;
            }
            audio {
                width: min(640px, 100%);
            }
            .state {
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
        `,
    ];

    constructor() {
        super();
        this.suspended = false;
        this.streamUrl = '';
        this.kind = 'audio';
        this.originalName = '';
    }

    private pauseMedia(): void {
        this.renderRoot.querySelector<HTMLMediaElement>('video, audio')?.pause();
    }

    protected override willUpdate(changed: PropertyValues<this>): void {
        super.willUpdate(changed);
        if (this.suspended || changed.has('streamUrl') || changed.has('kind')) this.pauseMedia();
    }

    override disconnectedCallback(): void {
        this.pauseMedia();
        super.disconnectedCallback();
    }

    private onPlay(event: Event): void {
        if (event.target instanceof HTMLMediaElement && (this.suspended || !this.isConnected)) {
            event.target.pause();
        }
    }

    override render(): TemplateResult {
        const streamUrl = this.streamUrl;
        if (typeof streamUrl !== 'string' || streamUrl.length === 0) {
            return html`<div class="state">${documentLabel(this, 'missing_stream_url')}</div>`;
        }
        if (this.kind === 'video') {
            return html`<video controls playsinline preload="metadata" aria-label=${this.originalName}
                @play=${this.onPlay} src=${streamUrl}></video>`;
        }
        return html`<audio controls preload="metadata" aria-label=${this.originalName}
            @play=${this.onPlay} src=${streamUrl}></audio>`;
    }
}

customElements.define('platform-document-media-viewer', PlatformDocumentMediaViewer);
