import { responsiveColumns } from './grid.styles.js';
import { css } from 'lit';

/** Shared by numeric cards and text or code summaries that need their own markup. */
export const metricSurface = css`
    box-sizing: border-box;
    min-width: 0;
    padding: var(--space-3);
    background: var(--glass-solid-subtle);
    border: 1px solid var(--glass-border-subtle);
    border-radius: var(--radius-md);
    overflow-wrap: anywhere;
`;

export const metricCaption = css`
    font-size: var(--text-xs);
    line-height: 1.35;
    color: var(--text-tertiary);
    text-transform: uppercase;
    letter-spacing: var(--tracking-wide);
    overflow-wrap: anywhere;
    text-wrap: balance;
`;

export const metricGrid = css`
    display: grid;
    gap: var(--space-3);
    ${responsiveColumns('auto-fit', 140)}
`;
