import { css } from 'lit';

export const attachmentMenu = css`
    position: absolute;
    top: calc(100% + 8px);
    right: 0;
    width: min(420px, 80vw);
    max-height: 360px;
    overflow: auto;
    z-index: 40;
    background: var(--networkle-surface-elevated);
    border: 1px solid var(--networkle-stroke);
    border-radius: var(--radius-lg);
    box-shadow: var(--glass-shadow-medium);
    padding: var(--space-2);
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
`;

export const attachmentName = css`
    margin: 0;
    font-size: 14px;
    line-height: 18px;
    color: var(--text-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
`;

export const attachmentMeta = css`
    margin: 0;
    font-size: 12px;
    line-height: 16px;
    color: var(--networkle-note-text-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
`;

export const attachmentAction = css`
    width: 28px;
    height: 28px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border: none;
    border-radius: var(--radius-full);
    background: transparent;
    color: var(--networkle-note-text-muted);
    cursor: pointer;
    text-decoration: none;
`;

export const attachmentRow = css`
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--space-2);
    padding: 8px;
    border-radius: var(--radius-md);
    background: transparent;
    cursor: pointer;
`;

export const attachmentCount = css`
    position: absolute;
    right: -2px;
    top: -2px;
    min-width: 18px;
    height: 18px;
    border-radius: 999px;
    background: var(--accent);
    color: var(--text-on-accent);
    font-size: 11px;
    line-height: 18px;
    text-align: center;
    padding: 0 5px;
    box-sizing: border-box;
    border: 1px solid var(--networkle-surface-elevated);
    font-weight: 600;
`;
