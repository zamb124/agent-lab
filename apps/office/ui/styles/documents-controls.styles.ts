import { css } from 'lit';

export const documentsPanelActionStyles = css`
    .actions {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: var(--space-2);
        padding-block-end: var(--space-3);
        border-bottom: 1px solid var(--documents-explorer-divider);
    }
    .actions .btn:not(.favorite) {
        flex: 1 1 auto;
        padding-inline: var(--space-3);
    }
    .actions .favorite {
        width: var(--control-height);
        padding-inline: var(--space-2);
    }
`;
