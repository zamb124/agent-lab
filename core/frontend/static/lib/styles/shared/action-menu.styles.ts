import { css } from 'lit';

export const menuSurface = css`
    box-sizing: border-box;
    padding: var(--space-1);
    background: var(--glass-solid-strong);
    border: 1px solid var(--glass-border-medium);
    border-radius: var(--radius-lg);
    box-shadow: var(--glass-shadow-medium);
`;

export const menuItem = css`
    box-sizing: border-box;
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    min-height: var(--control-height-compact);
    padding: var(--space-2) var(--space-3);
    border: none;
    border-radius: var(--radius-sm);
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
    box-sizing: border-box;
    flex: none;
    padding: 0;
    width: var(--dense-action-size);
    height: var(--dense-action-size);
    border: none;
    border-radius: var(--radius-full);
    background: transparent;
    color: var(--text-secondary);
    cursor: pointer;
    transition: var(--motion-transition-interactive);
`;
