import { css } from 'lit';

export const toolbarAction = css`
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 3px var(--space-2);
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-tertiary);
    font-family: inherit;
    font-size: var(--text-xs);
    cursor: pointer;
`;
