import { css, html } from 'lit';
import './platform-button.js';

export const hoverPreviewStyles = css`
    :host { display: contents; }
    .preview {
        display: flex;
        flex-direction: column;
        gap: var(--space-2);
    }
    .preview__header {
        display: flex;
        align-items: flex-start;
        gap: var(--space-2);
    }
    .preview__meta {
        min-width: 0;
        display: flex;
        flex-direction: column;
        gap: var(--space-1);
    }
    .preview__title {
        margin: 0;
        color: var(--text-primary);
        font-size: var(--text-sm);
        font-weight: var(--font-bold);
        line-height: 1.3;
        overflow-wrap: anywhere;
    }
    .preview__sub {
        display: flex;
        align-items: center;
        gap: var(--space-2);
        flex-wrap: wrap;
        color: var(--text-secondary);
        font-size: var(--text-xs);
    }
    .preview__description {
        margin: 0;
        color: var(--text-secondary);
        font-size: var(--text-xs);
        line-height: 1.35;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
    }
    .preview__footer {
        display: flex;
        justify-content: flex-end;
    }
    .preview__center {
        display: flex;
        align-items: center;
        justify-content: center;
        min-height: 76px;
        color: var(--text-secondary);
        font-size: var(--text-xs);
    }
`;

export function renderPreviewFooter(label: string, open: () => void) {
    return html`
        <div class="preview__footer">
            <platform-button variant="secondary" density="compact" icon="arrow-right" aria-label=${label} @click=${open}></platform-button>
        </div>
    `;
}
