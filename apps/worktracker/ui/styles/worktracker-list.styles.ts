import { css } from 'lit';

export const worktrackerListStyles = css`
    ::slotted(.wt-list-row) {
        display: block;
        min-width: 0;
        box-sizing: border-box;
    }
    ::slotted(.wt-list-row:not(:first-child)) {
        border-block-start: var(--worktracker-divider);
    }
    ::slotted(.wt-list-row[selected]) {
        background: var(--accent-subtle);
        box-shadow: inset 3px 0 0 var(--accent);
        border-radius: var(--radius-md);
    }
`;
