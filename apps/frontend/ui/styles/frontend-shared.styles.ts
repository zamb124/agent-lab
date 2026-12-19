import { css } from 'lit';

export const statusChip = css`
    padding: 2px 8px;
    border-radius: var(--radius-full);
    font-size: var(--text-xs);
    background: var(--glass-solid-medium);
    color: var(--text-secondary);
`;

export const statusTagStyles = css`
    .status-tag {
        ${statusChip}
        display: inline-block;
        justify-self: start;
    }
    .status-tag:is(.running, .pending) { background: var(--accent); color: var(--text-on-accent); }
    .status-tag:is(.active, .success, .completed, .executed, .indexed) { background: var(--success); color: var(--text-on-accent); }
    .status-tag:is(.failed, .error) { background: var(--error); color: var(--text-on-accent); }
    .status-tag:is(.paused, .refunded, .disabled, .fetching) { background: var(--warning); color: var(--text-on-accent); }
    .status-tag.cancelled { background: var(--glass-solid-subtle); }
`;

export const marketingHeading = css`
    font-family: var(--font-sans);
    letter-spacing: var(--tracking-tight);
    font-size: 32px;
    font-weight: 500;
    color: var(--text-secondary);
    margin: 0 0 60px 0;
    text-align: center;
`;

export const pageMessage = css`
    padding: var(--space-8) var(--space-6);
    text-align: center;
    background: var(--glass-solid-subtle);
    border: 1px dashed var(--glass-border-subtle);
    border-radius: var(--radius-lg);
`;
