import { css } from 'lit';

/** Header and slotted rows measure the same space inside the table border. */
export const fileSelectionStyles = css`
    .file-select {
        display: grid;
        place-items: center;
        min-height: var(--control-height-compact);
        cursor: pointer;
    }
    .file-select input {
        width: 1rem;
        height: 1rem;
        margin: 0;
        accent-color: var(--accent);
        cursor: pointer;
    }
    .file-select input:focus-visible { outline: var(--focus-outline); }
    @media (pointer: coarse), (hover: none) {
        .file-select {
            min-width: var(--control-min-tap-target);
            min-height: var(--control-min-tap-target);
        }
    }
`;

export const fileTableLayout = css`
    ${fileSelectionStyles}
    @media (pointer: coarse), (hover: none) {
        .head-row, .row {
            --_selection-size: var(--control-min-tap-target);
            --_actions-size: var(--control-min-tap-target);
            min-height: var(--control-min-tap-target);
        }
    }
    .head-row, .row {
        display: grid;
        grid-template-columns: var(--platform-file-row-columns, var(--_selection-size, 2rem) minmax(10rem, 1fr) 6rem 8rem 7rem 8rem 6rem var(--_actions-size, 2.5rem));
        gap: var(--space-3);
        align-items: center;
        padding: 0 var(--space-3);
    }
    @container file-list (max-width: 57rem) {
        .head-row, .row {
            grid-template-columns: var(--_selection-size, 2rem) minmax(0, 1fr) 6rem 8rem var(--_actions-size, 2.5rem);
        }
        .cell-hide-mobile:nth-child(n+5) { display: none; }
    }
    @container file-list (max-width: 34rem) {
        .head-row, .row {
            grid-template-columns: var(--platform-file-row-columns-mobile, var(--_selection-size, 2rem) minmax(0, 1fr) var(--_actions-size, 2.5rem));
        }
        .cell-hide-mobile { display: none; }
    }
`;
