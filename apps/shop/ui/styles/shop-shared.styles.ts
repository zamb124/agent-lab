import { css } from 'lit';

export const shopBadge = css`
    font-size: var(--text-xs);
    padding: 2px 8px;
    border-radius: var(--radius-full);
    background: color-mix(in srgb, var(--text-primary) 8%, transparent);
    color: var(--text-secondary);
    white-space: nowrap;
`;

export const filterChip = css`
    border: 1px solid var(--glass-border-subtle);
    border-radius: var(--radius-full);
    padding: 4px 12px;
    font-size: var(--text-xs);
    cursor: pointer;
    background: transparent;
    color: var(--text-secondary);
    font: inherit;
`;

export const optionRow = css`
    display: flex;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-2) 0;
    font-size: var(--text-sm);
    color: var(--text-primary);
`;
