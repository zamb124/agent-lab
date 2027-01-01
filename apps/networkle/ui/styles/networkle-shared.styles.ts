import { suggestionItem, suggestionList } from '@platform/lib/styles/shared/action-menu.styles.js';
import { compactIconAction } from '@platform/lib/styles/shared/button.styles.js';
import { css, type CSSResult } from 'lit';

// При меньшей ширине фильтры, шкала времени и легенда перекрывают друг друга.
export const GRAPH_COMPACT_WIDTH = 920;

export function compactGraphPanel(styles: CSSResult): CSSResult {
    return css`
        @media (max-width: 767px) { ${styles} }
        @container networkle-graph (width < ${GRAPH_COMPACT_WIDTH}px) { ${styles} }
    `;
}

export const scoreBar = css`
    position: absolute;
    left: 0;
    top: 0;
    height: 100%;
    background: linear-gradient(90deg, var(--info), var(--accent-tertiary));
    opacity: 0.25;
`;

export const detailPanel = css`
    background: var(--glass-solid-subtle);
    border: 1px solid var(--glass-border-subtle);
    border-radius: var(--radius-xl);
    padding: var(--space-4);
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    min-width: 0;
`;

export const emptyHint = css`
    padding: var(--space-3);
    text-align: center;
    color: var(--text-tertiary);
    border: 1px dashed var(--networkle-stroke);
    border-radius: var(--radius-md);
`;

export const panelHeading = css`
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-weight: 600;
    color: var(--text-primary);
`;

export const entityIcon = css`
    width: 36px;
    height: 36px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: var(--selection-bg);
    color: var(--accent);
    border-radius: var(--radius-md);
`;

export const grantIcon = css`
    width: 28px;
    height: 28px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: var(--selection-bg);
    color: var(--accent);
    border-radius: var(--radius-sm);
`;

export const sectionDivider = css`
    font-size: var(--text-sm);
    font-weight: 600;
    color: var(--text-primary);
    padding-top: var(--space-2);
    border-top: 1px solid var(--networkle-stroke);
`;

export const emptyBlock = css`
    padding: var(--space-3);
    text-align: center;
    color: var(--text-tertiary);
    font-size: var(--text-xs);
    border: 1px dashed var(--networkle-stroke);
    border-radius: var(--radius-md);
`;

export const metaRow = css`
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-xs);
    color: var(--text-secondary);
`;

export const userTypeahead = css`
    .typeahead {
        display: grid;
        grid-template-columns: minmax(0, 1fr);
        gap: var(--toolbar-group-gap);
    }
    .typeahead .selected {
        display: inline-flex;
        align-items: center;
        gap: var(--toolbar-action-gap);
        width: fit-content;
        max-width: 100%;
        box-sizing: border-box;
        padding-inline-start: var(--space-3);
        overflow-wrap: anywhere;
        background: var(--selection-bg);
        border: 1px solid var(--accent);
        border-radius: var(--radius-full);
        color: var(--text-primary);
        font-size: var(--text-sm);
    }
    .typeahead .clear-btn { ${compactIconAction} }
    .typeahead .results { ${suggestionList} }
    .typeahead .result-row {
        ${suggestionItem}
        grid-template-columns: auto minmax(0, 1fr);
        column-gap: var(--space-2);
    }
    .typeahead .result-row platform-icon { grid-row: 1 / span 2; }
    .typeahead .result-row .email {
        grid-column: 2;
        font-size: var(--text-xs);
        color: var(--text-secondary);
    }
`;

export const scoreBadge = css`
    position: relative;
    z-index: 1;
    font-size: 9px;
    text-transform: uppercase;
    color: var(--text-tertiary);
    margin-left: auto;
    padding-right: 6px;
`;

export const accessRow = css`
    display: flex;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-3);
    background: var(--networkle-surface-muted);
    border: 1px solid var(--networkle-stroke);
    border-radius: var(--radius-md);
`;

export const entityTitle = css`
    font-weight: var(--font-semibold);
    color: var(--text-primary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
`;

export const metadataPanel = css`
    display: grid;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--networkle-stroke);
    border-radius: var(--radius-md);
    background: var(--networkle-surface-muted);
`;

export const centeredPageState = css`
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--space-3);
    height: 100%;
    color: var(--text-secondary);
    text-align: center;
    padding: var(--space-6);
`;

export const boardColumn = css`
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--networkle-stroke);
    border-radius: var(--radius-md);
    background: var(--networkle-surface-muted);
`;
