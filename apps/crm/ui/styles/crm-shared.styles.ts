import { css, type CSSResult } from 'lit';

// При меньшей ширине фильтры, шкала времени и легенда перекрывают друг друга.
export const GRAPH_COMPACT_WIDTH = 920;

export function compactGraphPanel(styles: CSSResult): CSSResult {
    return css`
        @media (max-width: 767px) { ${styles} }
        @container crm-graph (width < ${GRAPH_COMPACT_WIDTH}px) { ${styles} }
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
    border: 1px dashed var(--crm-stroke);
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
    border-top: 1px solid var(--crm-stroke);
`;

export const emptyBlock = css`
    padding: var(--space-3);
    text-align: center;
    color: var(--text-tertiary);
    font-size: var(--text-xs);
    border: 1px dashed var(--crm-stroke);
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

export const clearSelection = css`
    background: transparent;
    border: none;
    color: var(--text-tertiary);
    cursor: pointer;
    padding: 0;
    display: inline-flex;
    align-items: center;
`;

export const crmPageHeaderStyles = css`
    .mobile-header-icon-btn {
        width: var(--control-height);
        height: var(--control-height);
        flex-shrink: 0;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        border-radius: var(--radius-md);
        border: 1px solid var(--glass-border-medium);
        background: var(--glass-solid-strong);
        color: var(--text-primary);
        cursor: pointer;
        box-shadow: var(--glass-shadow-subtle);
        padding: 0;
    }
    .mobile-header-icon-btn:hover { background: var(--glass-solid-medium); }
    .header-search {
        display: flex;
        align-items: center;
        gap: var(--space-2);
        min-width: 0;
    }
    .header-search .search-box { flex: 1; min-width: 0; }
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

export const toolbarAction = css`
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    min-height: 40px;
    padding: 0 18px;
    border: none;
    border-radius: 20px;
    font-size: var(--text-sm);
    font-weight: 600;
    cursor: pointer;
`;

export const accessRow = css`
    display: flex;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-3);
    background: var(--crm-surface-muted);
    border: 1px solid var(--crm-stroke);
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
    border: 1px solid var(--crm-stroke);
    border-radius: var(--radius-md);
    background: var(--crm-surface-muted);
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
    border: 1px solid var(--crm-stroke);
    border-radius: var(--radius-md);
    background: var(--crm-surface-muted);
`;
