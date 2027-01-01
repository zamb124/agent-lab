import { css } from 'lit';
import { countBadge } from '@platform/lib/styles/shared/badge.styles.js';

export const resultChangeStyles = css`
    .node-run-result-change-badge {
        ${countBadge}
        align-self: start;
        font-family: var(--font-mono);
        font-weight: var(--font-bold);
    }
    [data-change-type='added'] > .node-run-result-change-badge {
        color: var(--success);
        background: var(--success-bg);
        border: 1px solid var(--success-border);
    }
    [data-change-type='changed'] > .node-run-result-change-badge {
        color: var(--warning);
        background: var(--warning-bg);
        border: 1px solid var(--warning-border);
    }
    [data-change-type='removed'] > .node-run-result-change-badge {
        color: var(--error);
        background: var(--error-bg);
        border: 1px solid var(--error-border);
    }
`;

export const evaluationHeading = css`
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    color: var(--text-tertiary);
    font-size: var(--text-xs);
    font-weight: var(--font-semibold);
    text-transform: uppercase;
    letter-spacing: 0;
`;

export const createCard = css`
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-3);
    border-radius: var(--radius-md);
    border: 1px solid var(--glass-border-subtle);
    background: var(--glass-tint-subtle);
    margin-bottom: var(--space-3);
`;

export const serverMeta = css`
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-xs);
    color: var(--text-tertiary);
`;

export const serverChip = css`
    display: inline-block;
    padding: 2px var(--space-2);
    border-radius: var(--radius-full);
    background: var(--info-bg);
    color: var(--text-blue);
    font-size: var(--text-xs);
    font-weight: var(--font-medium);
`;

export const evaluationLayout = css`
    display: flex;
    flex: 1;
    width: 100%;
    min-width: 0;
    min-height: 0;
    color: var(--text-primary);
`;

export const editorSummary = css`
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-md);
    background: var(--glass-solid-medium);
`;
