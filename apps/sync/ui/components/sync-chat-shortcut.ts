import { css, html, nothing } from 'lit';
import type { TemplateResult } from 'lit';
import type { ChannelRead } from '@platform/lib/events/wire/sync.gen.js';

type ChatCounts = Pick<ChannelRead, 'unread_count' | 'mention_unread_count'>;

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
`;

export function chatShortcut(name: string, avatar: TemplateResult, open: () => void, counts?: ChatCounts): TemplateResult {
    return html`
        <button type="button" class="shortcut" title=${name} aria-label=${name} @click=${open}>
            ${avatar}
            ${counts ? chatBadges(counts, true) : nothing}
        </button>
    `;
}

export const chatBadgeStyles = css`
    .badge {
        box-sizing: border-box;
        min-width: 20px;
        height: 20px;
        padding: 0 var(--space-1);
        border-radius: var(--radius-full);
        background: var(--accent);
        color: var(--text-on-accent);
        font-size: var(--text-xs);
        font-variant-numeric: tabular-nums;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        font-weight: var(--font-bold);
        box-shadow: var(--glass-shadow-subtle);
    }
    .badge.mention { background: var(--error); }
    :host([compact]) .badge {
        position: absolute;
        inset-block-start: 0;
        inset-inline-end: 0;
    }
`;

export function chatBadges(
    { unread_count = 0, mention_unread_count = 0 }: ChatCounts,
    compact = false,
): TemplateResult {
    const count = (value: number) => value > 99 ? '99+' : value;
    return html`
        ${mention_unread_count > 0 ? html`<span class="badge mention">@${count(mention_unread_count)}</span>` : nothing}
        ${unread_count > 0 && !(compact && mention_unread_count > 0)
            ? html`<span class="badge">${count(unread_count)}</span>` : nothing}
    `;
}
