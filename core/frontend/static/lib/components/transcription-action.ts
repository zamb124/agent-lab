import { css, html } from 'lit';
import { compactIconAction } from '../styles/shared/button.styles.js';
import { priceActionStyles } from '../styles/shared/price-action.styles.js';
import './platform-icon.js';
import './platform-price-chip.js';

export const transcriptionActionStyles = css`
    ${priceActionStyles}
    .price-action { --price-target: var(--dense-action-size); }
    .transcribe-btn {
        ${compactIconAction}
        --button-height: var(--price-target);
        color: inherit;
    }
    .transcribe-btn:enabled:hover { background: var(--accent-subtle); color: inherit; }
`;

export function transcriptionAction(label: string, request: () => void, busy = false) {
    return html`<span class="price-action">
        <button type="button" class="transcribe-btn" title=${label} aria-label=${label}
            ?disabled=${busy} @click=${request}>
            <platform-icon name=${busy ? 'hourglass-top' : 'text-fields'} size="16"></platform-icon>
        </button>
        <platform-price-chip action="stt" compact></platform-price-chip>
    </span>`;
}
