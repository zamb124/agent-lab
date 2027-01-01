import { css } from 'lit';
import { countBadge } from './badge.styles.js';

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
    min-height: var(--toolbar-action-height);
    padding: var(--space-2) var(--space-3);
    border: none;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-primary);
    font-family: inherit;
    font-size: var(--text-sm);
    font-weight: var(--font-medium);
    line-height: 1.4;
    text-align: start;
    overflow-wrap: anywhere;
    cursor: pointer;
    &:focus-visible { outline: var(--focus-outline); outline-offset: -2px; }
    & > platform-icon { flex: none; }
`;

export const menuStack = css`
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    grid-auto-rows: max-content;
    gap: var(--toolbar-action-gap);
    align-content: start;
`;

export const menuList = css`
    ${menuSurface}
    ${menuStack}
`;

export const compactMenuItem = css`
    min-height: var(--dense-action-size);
    padding: var(--space-1) var(--space-2);
`;

export const radioMenuItem = css`
    min-height: max(var(--control-height), var(--toolbar-action-height));
    border-radius: var(--radius-md);
`;

export const choiceRow = css`
    ${menuItem}
    ${radioMenuItem}
    border: 1px solid transparent;
    background: var(--glass-tint-subtle);
    transition: var(--motion-transition-colors);
    & > .choice-count {
        ${countBadge}
        margin-inline-start: auto;
        background: var(--glass-tint-medium);
        color: var(--text-secondary);
    }
    @media (hover: hover) and (pointer: fine) {
        &:hover { background: var(--glass-tint-medium); }
    }
    &[aria-current="true"] {
        border-color: var(--accent);
        background: var(--accent-subtle);
        color: var(--accent);
    }
`;

export const suggestionList = css`
    ${menuList}
    max-height: min(240px, 40dvh);
    overflow-y: auto;
    overscroll-behavior: contain;
`;

export const suggestionItem = css`
    ${menuItem}
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 2px;
    &:is(:hover, :focus-visible, .active) { background: var(--glass-tint-medium); }
`;
