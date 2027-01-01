import { css } from 'lit';

/** The border is inside the minimum height. Larger text can grow the badge. */
const badgeFrame = css`
    display: inline-flex;
    align-items: center;
    justify-content: center;
    box-sizing: border-box;
    min-height: var(--badge-min-height);
    border-radius: var(--radius-full);
    font-size: var(--text-xs);
    line-height: 1.25;
`;

export const countBadge = css`
    ${badgeFrame}
    flex-shrink: 0;
    min-width: var(--badge-min-height);
    padding: 0 var(--space-1);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
    font-weight: var(--font-semibold);
`;

/** Compact counters anchored to an icon. Keep the underlying action clickable. */
export const overlayCountBadge = css`
    ${countBadge}
    --badge-min-height: var(--badge-overlay-size);
    position: absolute;
    font-size: 10px;
    line-height: 1;
    pointer-events: none;
    @media (forced-colors: active) { outline: 1px solid ButtonText; }
`;

/** Numbered instructions. Nested step indicators use the smaller countBadge. */
export const stepNumberBadge = css`
    ${countBadge}
    --badge-min-height: var(--badge-step-size);
    background: var(--accent-subtle);
    color: var(--accent);
`;

export const labelBadge = css`
    ${badgeFrame}
    gap: var(--space-1);
    padding: 1px var(--space-2);
    text-align: center;
    text-wrap: balance;
    max-width: 100%;
    overflow-wrap: anywhere;
    & > platform-icon { flex-shrink: 0; }
`;

export const outlinedBadge = css`
    ${labelBadge}
    border: 1px solid var(--glass-border-subtle);
    background: var(--glass-solid-subtle);
    color: var(--text-secondary);
`;

export const mutedBadge = css`
    ${labelBadge}
    background: var(--glass-solid-medium);
    color: var(--text-secondary);
    font-weight: var(--font-medium);
`;

/** Non-interactive status, unread and legend markers. The host supplies the colour. */
export const statusDot = css`
    display: inline-block;
    flex: none;
    inline-size: 8px;
    block-size: 8px;
    border-radius: 50%;
`;

export const updateIndicator = css`
    ${statusDot}
    position: absolute;
    top: 2px;
    right: 2px;
    background: var(--warning);
    box-shadow: 0 0 6px var(--warning);
    pointer-events: none;
`;
