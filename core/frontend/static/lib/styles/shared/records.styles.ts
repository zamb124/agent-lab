import { css } from 'lit';

export const sectionCaption = css`
    font-size: var(--text-xs);
    font-weight: var(--font-semibold);
    color: var(--text-tertiary);
    letter-spacing: var(--tracking-wide);
`;

const inlineMessage = css`
    display: flex;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    font-size: var(--text-sm);
    line-height: 1.35;
    overflow-wrap: anywhere;
    & > platform-icon { flex-shrink: 0; }
`;

export const inlineNotice = css`
    ${inlineMessage}
    align-items: center;
    background: color-mix(in srgb, var(--accent) 10%, transparent);
    color: var(--text-primary);
`;

export const inlineAlert = css`
    ${inlineMessage}
    align-items: flex-start;
    background: color-mix(in srgb, var(--error) 14%, transparent);
    color: var(--error);
`;

export const rowTitle = css`
    color: var(--text-primary);
    font-weight: var(--font-medium);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
`;

export const rowMeta = css`
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--text-tertiary);
    font-size: var(--text-xs);
`;

export const resultCard = css`
    padding: var(--space-4);
    background: var(--glass-solid-subtle);
    border: 1px solid var(--glass-border-subtle);
    border-radius: var(--radius-lg);
    transition: var(--motion-transition-interactive);
`;

export const navigationHeading = css`
    ${sectionCaption}
    margin-bottom: var(--space-3);
    padding: 0 var(--space-3);
`;

export const workspaceOption = css`
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    background: var(--glass-tint-subtle);
    border: 1px solid var(--glass-border-subtle);
    border-radius: var(--control-radius);
    color: var(--text-primary);
    font: inherit;
    font-size: var(--text-sm);
    text-align: left;
    cursor: pointer;
    transition: var(--motion-transition-interactive);
`;

export const inlineHeading = css`
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
    font-weight: var(--font-semibold);
    color: var(--text-primary);
`;

export const emptyActions = css`
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-6);
    text-align: center;
    color: var(--text-tertiary);
`;

const compactTableStyles = css`
    .records-table-scroll {
        overflow: visible;
        border: none;
        background: transparent;
    }
    .records-table,
    .records-table thead,
    .records-table tbody,
    .records-table tr,
    .records-table td {
        display: block;
        width: 100%;
        min-width: 0;
        box-sizing: border-box;
    }
    .records-table thead {
        display: none;
    }
    .records-table tbody {
        display: grid;
        grid-template-columns: minmax(0, 1fr);
        gap: var(--page-card-gap);
    }
    .records-table tr {
        padding: var(--space-2) var(--space-4);
        border: 1px solid var(--border-subtle);
        border-radius: var(--radius-lg);
        background: var(--glass-solid-subtle);
    }
    .records-table td {
        display: grid;
        grid-template-columns: minmax(5.5rem, 32%) minmax(0, 1fr);
        gap: var(--space-2);
        padding: var(--space-2) 0;
        align-items: baseline;
        overflow-wrap: anywhere;
        font-size: var(--text-ui);
        border-top: none;
    }
    .records-table td::before {
        content: attr(data-label);
        color: var(--text-secondary);
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        text-transform: uppercase;
        letter-spacing: var(--tracking-wide);
    }
    .records-table td[colspan],
    .records-table td.record-controls {
        display: block;
        padding-top: var(--space-2);
    }
    .records-table td[colspan]::before,
    .records-table td.record-controls::before {
        display: none;
    }
    .record-actions {
        justify-content: flex-start;
    }
`;

/** Label each ordinary cell with data-label for the compact card layout. */
export const responsiveTableStyles = css`
    .records-table-scroll {
        overflow-x: auto;
        overflow-y: auto;
        min-width: 0;
        max-width: 100%;
        border: 1px solid var(--border-subtle);
        border-radius: var(--radius-xl);
        background: var(--glass-solid-subtle);
        -webkit-overflow-scrolling: touch;
    }
    .records-table {
        width: 100%;
        min-width: 0;
        table-layout: fixed;
        border-collapse: separate;
        border-spacing: 0;
        color: var(--text-secondary);
    }
    .records-table th,
    .records-table td {
        padding: var(--space-3);
        text-align: start;
        overflow-wrap: anywhere;
        vertical-align: middle;
    }
    .records-table th {
        position: sticky;
        top: 0;
        z-index: 1;
        color: var(--text-tertiary);
        font-size: var(--text-xs);
        text-transform: uppercase;
        letter-spacing: var(--tracking-wide);
        background: var(--glass-solid-medium);
        border-bottom: 1px solid var(--border-subtle);
        backdrop-filter: blur(16px);
        -webkit-backdrop-filter: blur(16px);
    }
    .records-table td {
        border-top: 1px solid var(--border-subtle);
    }
    .records-table tbody tr:first-child td {
        border-top: none;
    }
    .records-table tbody tr:hover td {
        background: var(--glass-tint-subtle);
    }
    .record-details {
        min-width: 0;
    }
    .record-details summary {
        cursor: pointer;
        color: var(--text-primary);
        font-weight: var(--font-medium);
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
        padding-block: var(--space-1);
    }
    .record-details[open] summary {
        white-space: normal;
    }
    .record-details summary::marker {
        color: var(--text-tertiary);
    }
    .record-key {
        box-sizing: border-box;
        display: inline-flex;
        max-width: 100%;
        padding: var(--space-1) var(--space-2);
        border-radius: var(--radius-md);
        background: var(--glass-tint-subtle);
        color: var(--text-primary);
        font-size: var(--text-xs);
        line-height: 1.4;
        word-break: break-all;
        overflow-wrap: anywhere;
    }
    .record-actions {
        display: flex;
        flex-direction: row;
        align-items: center;
        justify-content: flex-end;
        gap: var(--space-2);
        flex-wrap: wrap;
    }
    @media (max-width: 767px) {
        ${compactTableStyles}
    }
    @container (max-width: 767px) {
        ${compactTableStyles}
    }
`;
