import { css, html, nothing } from 'lit';
import type { TemplateResult } from 'lit';

export const chatShortcutStyles = css`
    :host([compact]) {
        flex: none;
        padding: 0;
        border-radius: var(--radius-lg);
    }
    .shortcut {
        position: relative;
        display: grid;
        place-items: center;
        width: 100%;
        min-height: 48px;
        padding: var(--space-1);
        border: none;
        border-radius: inherit;
        background: transparent;
        cursor: pointer;
    }
    .shortcut:hover { background: var(--glass-tint-medium); }
    .shortcut:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
    .shortcut .avatar { width: 36px; height: 36px; }
    .shortcut .unread {
        position: absolute;
        top: 0;
        right: 0;
        padding: 0 var(--space-1);
        border-radius: var(--radius-full);
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        background: var(--accent);
        color: var(--text-on-accent);
    }
`;

export function chatShortcut(name: string, avatar: TemplateResult, open: () => void, unread = 0): TemplateResult {
    return html`
        <button type="button" class="shortcut" title=${name} @click=${open}>
            ${avatar}
            ${unread > 0 ? html`<span class="unread">${unread}</span>` : nothing}
        </button>
    `;
}
