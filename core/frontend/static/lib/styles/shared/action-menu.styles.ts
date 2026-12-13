import { css } from 'lit';

export const menuItem = css`
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    min-height: var(--control-height-compact);
    padding: var(--space-2) var(--space-3);
    border: none;
    border-radius: var(--control-radius-dense);
    background: transparent;
    color: var(--text-primary);
    font-size: var(--text-sm);
    text-align: left;
    cursor: pointer;
`;

export const menuTrigger = css`
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: var(--control-height-dense);
    height: var(--control-height-dense);
    border: none;
    border-radius: var(--control-radius-dense);
    background: transparent;
    color: var(--text-secondary);
    cursor: pointer;
    transition: var(--motion-transition-interactive);
`;
