import { css, html, nothing } from 'lit';
import '@platform/lib/components/platform-button.js';
import '@platform/lib/components/platform-icon.js';

interface DraftFeedback {
    target: string;
    labels: string[];
    lines?: number[];
}

// Keyed by the actual immutable revision. No markers or chat data are stored in the published document.
export const draftFeedback = new WeakMap<object, DraftFeedback>();

export const draftFeedbackStyles = css`
    .draft-feedback {
        display: flex;
        align-items: center;
        gap: var(--space-2);
        padding: var(--space-1) var(--space-3);
        color: var(--text-primary);
        background: color-mix(in oklab, var(--success) 9%, var(--bg-primary));
        border-block-end: 1px solid color-mix(in oklab, var(--success) 27%, transparent);
        font-size: var(--text-sm);
        min-width: 0;
    }
    .draft-feedback[slot="header-status"] {
        border: none;
        border-radius: var(--radius-full);
        padding: 0 0 0 var(--space-3);
        margin-inline: var(--space-2);
        font-size: var(--text-xs);
        gap: var(--space-1);
        color: var(--success);
    }
    .draft-feedback[slot="header-status"] platform-button { background: var(--glass-tint-medium); }
    @container node-panel (max-width: 39rem) {
        .draft-feedback[slot="header-status"] { padding: 0; }
        .draft-feedback[slot="header-status"] :is(strong, platform-icon) { display: none; }
    }
    @container node-panel (max-width: 25rem) {
        .draft-feedback[slot="header-status"] platform-button span { display: none; }
        .draft-feedback[slot="header-status"] platform-button platform-icon { display: block; }
    }
    .draft-feedback platform-icon { color: var(--success); }
    .draft-feedback :is(strong, platform-button) { flex-shrink: 0; }
    .draft-feedback > span {
        color: var(--text-secondary);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        flex: 1;
    }
    [data-lara-change] {
        outline: 2px solid color-mix(in oklab, var(--success) 66%, transparent);
        outline-offset: -2px;
    }
    @media (prefers-reduced-motion: no-preference) {
        [data-lara-change] { animation: draft-reveal 600ms ease-out; }
        @keyframes draft-reveal {
            from { outline-width: 4px; outline-offset: -4px; }
            to { outline-width: 2px; outline-offset: -2px; }
        }
    }
`;

export function renderDraftFeedback(feedback: DraftFeedback, t: (key: string) => string, undo: () => void, header = false) {
    const summary = feedback.labels.join(' · ');
    const label = t('interface_editor.undo');
    return html`<div class="draft-feedback" role="status" slot=${header ? 'header-status' : nothing} title=${summary}>
        <platform-icon name="check" size="16" aria-hidden="true"></platform-icon>
        <strong>${t('interface_editor.review_applied')}</strong>
        ${header ? nothing : html`<span>${summary}</span>`}
        <platform-button variant="ghost" toolbar density="compact" aria-label=${label} @click=${undo}>
            ${header ? html`<platform-icon name="rotate-ccw" size="14"></platform-icon>` : nothing}
            <span>${label}</span>
        </platform-button>
    </div>`;
}
