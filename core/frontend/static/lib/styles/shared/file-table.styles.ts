import { css } from 'lit';

/** Header and slotted rows measure the same space inside the table border. */
export const fileTableLayout = css`
    .head-row, .row {
        display: grid;
        grid-template-columns: var(--platform-file-row-columns, 2rem minmax(10rem, 1fr) 6rem 8rem 7rem 8rem 6rem 2.5rem);
        gap: var(--space-3);
        align-items: center;
        padding: 0 var(--space-3);
    }
    @container file-list (max-width: 57rem) {
        .head-row, .row {
            grid-template-columns: 2rem minmax(0, 1fr) 6rem 8rem 2.5rem;
        }
        .cell-hide-mobile:nth-child(n+5) { display: none; }
    }
    @container file-list (max-width: 34rem) {
        .head-row, .row {
            grid-template-columns: var(--platform-file-row-columns-mobile, 2rem minmax(0, 1fr) 2.5rem);
        }
        .cell-hide-mobile { display: none; }
    }
`;
