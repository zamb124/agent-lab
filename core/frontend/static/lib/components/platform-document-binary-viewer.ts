/**
 * platform-document-binary-viewer — Lit viewer для binary handler (без iframe).
 */
import { html, css } from 'lit';
import type { CSSResultGroup, PropertyDeclarations, TemplateResult } from 'lit';
import { PlatformElement } from '../platform-element/index.js';
import { documentLabel } from './document-viewer-labels.js';
import { buttonStyles } from '../styles/shared/button.styles.js';
import { formatFileSize } from '../utils/format-file-size.js';

export class PlatformDocumentBinaryViewer extends PlatformElement {
    static i18nNamespace = 'platform';

    static override properties: PropertyDeclarations = {
        downloadUrl: { type: String, attribute: 'download-url' },
        originalName: { type: String, attribute: 'original-name' },
        contentType: { type: String, attribute: 'content-type' },
        fileSize: { type: Number, attribute: 'file-size' },
    };

    declare downloadUrl: string;
    declare originalName: string;
    declare contentType: string;
    declare fileSize: number;

    static override styles: CSSResultGroup = [
        PlatformElement.styles,
        buttonStyles,
        css`
            :host {
                display: flex;
                flex: 1;
                min-width: 0;
                min-height: 0;
                height: 100%;
                align-items: center;
                justify-content: center;
                background: var(--bg-secondary);
            }
            .panel {
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: var(--space-3);
                padding: var(--space-6);
                border-radius: var(--radius-lg);
                border: 1px solid var(--glass-border-subtle);
                background: var(--glass-solid-medium);
                box-sizing: border-box;
                max-width: min(480px, 100%);
                overflow-wrap: anywhere;
                text-align: center;
            }
            .name {
                font-size: var(--text-base);
                font-weight: var(--font-semibold);
                color: var(--text-primary);
                word-break: break-word;
            }
            .meta {
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
            .state {
                color: var(--text-secondary);
                font-size: var(--text-sm);
            }
        `,
    ];

    constructor() {
        super();
        this.downloadUrl = '';
        this.originalName = '';
        this.contentType = '';
        this.fileSize = 0;
    }

    override render(): TemplateResult {
        const downloadUrl = this.downloadUrl;
        if (typeof downloadUrl !== 'string' || downloadUrl.length === 0) {
            return html`<div class="state">${documentLabel(this, 'missing_download_url')}</div>`;
        }
        const sizeLabel = formatFileSize(this.fileSize);
        const typeLabel = this.contentType || documentLabel(this, 'unknown_type');
        return html`
            <div class="panel">
                <div class="name">${this.originalName}</div>
                <div class="meta">${typeLabel} · ${sizeLabel}</div>
                <a class="btn primary" href=${downloadUrl} download=${this.originalName}>
                    ${documentLabel(this, 'download')}
                </a>
            </div>
        `;
    }
}

customElements.define('platform-document-binary-viewer', PlatformDocumentBinaryViewer);
