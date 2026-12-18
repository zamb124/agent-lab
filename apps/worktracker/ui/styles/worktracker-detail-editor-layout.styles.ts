/**
 * Page detail layout — main column + inspector sidebar.
 */
import { css } from 'lit';

export const worktrackerDetailEditorLayoutStyles = css`
    :host([layout="page"]) {
        display: flex;
        flex-direction: row;
        flex: 1 1 auto;
        align-self: stretch;
        height: auto;
        align-items: flex-start;
        gap: var(--space-5);
        width: 100%;
        box-sizing: border-box;
    }
    :host([layout="page"]) .wt-page-main {
        flex: 1 1 0;
        min-width: 0;
        width: 100%;
    }
    :host([layout="page"]) .wt-inspector-sticky {
        flex: 0 0 var(--worktracker-inspector-width);
        width: var(--worktracker-inspector-width);
        min-width: 0;
    }
    .wt-inspector-sticky {
        position: sticky;
        top: var(--space-4);
        box-sizing: border-box;
        width: 100%;
    }
    @media (max-width: 767px) {
        :host([layout="page"]) { flex-direction: column; }
        :host([layout="page"]) .wt-page-main { flex: none; }
        .wt-inspector-sticky { position: static; }
    }
`;
