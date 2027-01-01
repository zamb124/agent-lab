import { css } from 'lit';
import { inlineIconAction } from './button.styles.js';

/** Selected values and draft attachments. Only the label yields to the remove action. */
export const removableChip = css`
    display: inline-flex;
    box-sizing: border-box;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    max-width: 100%;
    min-height: var(--control-height-compact);
    padding-block: 0;
    padding-inline: var(--space-3) var(--space-1);
    border-radius: var(--radius-full);
    font-size: var(--text-xs);
    & > platform-icon { flex: none; }

    @media (pointer: coarse), (hover: none) {
        min-height: calc(var(--control-min-tap-target) + 2px);
        padding-inline-end: 0;
    }
`;

export const chipLabel = css`
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
`;

export const chipRemove = css`
    ${inlineIconAction}
    @media (hover: hover) and (pointer: fine) {
        &:enabled:hover { color: var(--error); background: var(--error-bg); }
    }
`;
