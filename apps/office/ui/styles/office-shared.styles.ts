import { css } from 'lit';

export const actionMenu = css`
    position: absolute;
    top: calc(100% + 4px);
    right: 0;
    z-index: var(--platform-popover-z-index);
    min-width: 10rem;
    padding: var(--space-1);
    background: var(--glass-solid-strong);
    border: 1px solid var(--glass-border-medium);
    border-radius: var(--radius-lg);
    box-shadow: var(--glass-shadow-medium);
`;
