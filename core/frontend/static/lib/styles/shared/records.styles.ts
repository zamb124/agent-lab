import { css } from 'lit';
import { cardSurface } from './glass.styles.js';

/** Highlight the changed value without shifting its neighbours. */
export const changedValue = css`
    background: color-mix(in srgb, var(--change-accent, var(--accent)) 11%, transparent);
    box-shadow: -3px 0 var(--change-accent, var(--accent));
    border-radius: var(--radius-sm);
`;

// Adopt only on surfaces that render an explicit change marker. User HTML stays inert.
export const changeStyles = css`
    [data-remote-change] { ${changedValue} }
    [data-list-removal] {
        display: block;
        width: fit-content;
        padding: var(--space-1) var(--space-2);
        margin: var(--space-1) var(--space-2);
        font-size: var(--text-xs);
        font-weight: var(--font-medium);
        color: var(--text-primary);
    }
    @media (prefers-reduced-motion: no-preference) {
        [data-remote-change] { animation: platform-change-emphasis 480ms ease-out; }
        @keyframes platform-change-emphasis {
            from { background-color: color-mix(in srgb, var(--change-accent, var(--accent)) 23%, transparent); }
        }
    }
    @media (forced-colors: active) {
        [data-remote-change] { box-shadow: none; border-inline-start: 3px solid Highlight; }
    }
`;

export const publicLinkStyles = css`
    ${changeStyles}
    [data-public-link] {
        padding: var(--space-2);
        margin: calc(-1 * var(--space-2));
        min-width: 0;
    }
    .link-change-status {
        color: var(--accent);
        font-weight: var(--font-semibold);
        font-size: var(--text-sm);
        margin-bottom: var(--space-2);
    }
`;

export const sectionCaption = css`
    font-size: var(--text-xs);
    font-weight: var(--font-semibold);
    color: var(--text-tertiary);
    letter-spacing: var(--tracking-wide);
`;

const inlineMessage = css`
    display: flex;
    box-sizing: border-box;
    min-width: 0;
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

/** Non-blocking warnings keep the text readable and tint only the icon. */
export const inlineWarning = css`
    ${inlineMessage}
    align-items: flex-start;
    border: 1px solid var(--warning-border);
    background: var(--warning-bg);
    color: var(--text-primary);
    & > platform-icon { margin-block-start: 2px; color: var(--warning); }
`;

export const inlineSuccess = css`
    ${inlineMessage}
    align-items: flex-start;
    background: var(--success-bg);
    color: var(--success);
`;

export const inlineAlert = css`
    ${inlineMessage}
    align-items: flex-start;
    background: color-mix(in srgb, var(--error) 14%, transparent);
    color: var(--error);
`;

/** Standalone authentication and company form failures. */
export const formAlert = css`
    ${inlineAlert}
    justify-content: center;
    text-align: center;
    border: 1px solid var(--error-border);
    background: var(--error-bg);
`;

/** In a stack or grid, the parent owns the vertical gap. */
export const infoPanel = css`
    box-sizing: border-box;
    min-width: 0;
    padding: var(--space-3) var(--space-4);
    background: var(--glass-solid-medium);
    border: 1px solid var(--glass-border-subtle);
    border-inline-start: 3px solid var(--info);
    border-radius: var(--radius-md);
    color: var(--text-secondary);
    font-size: var(--text-sm);
    line-height: 1.5;
    overflow-wrap: anywhere;
`;

export const infoBanner = css`
    ${infoPanel}
    margin-bottom: var(--space-4);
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

export const navigationHeading = css`
    ${sectionCaption}
    margin-bottom: var(--space-3);
    padding: 0 var(--space-3);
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
        container: record-row / inline-size;
        padding: var(--space-2) var(--space-4);
        ${cardSurface}
    }
    .records-table td {
        display: grid;
        grid-template-columns: minmax(7rem, 32%) minmax(0, 1fr);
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
    }
    @container record-row (max-width: 20rem) {
        .records-table td {
            grid-template-columns: minmax(0, 1fr);
            gap: var(--space-1);
        }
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
        ${cardSurface}
        overflow: auto;
        max-width: 100%;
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
        color: var(--text-primary);
        padding-block: var(--space-1);
    }
    .record-details:not([open]) summary > span {
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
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

/** Одинаковая геометрия для участников и результатов поиска по людям. */
const memberRow = css`
    --user-chip-white-space: normal;
    flex: none;
    min-height: var(--control-height);
    display: flex;
    align-items: center;
    box-sizing: border-box;
    min-width: 0;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
`;

const candidateRow = css`
    ${memberRow}
    width: 100%;
    border: 0;
    background: transparent;
    color: inherit;
    font: inherit;
    text-align: start;
    cursor: pointer;
    &:enabled:hover { background: var(--glass-solid-medium); }
    &:focus-visible { outline: var(--focus-outline); outline-offset: -2px; }
    &:disabled { cursor: default; opacity: 0.6; }
`;

/** Member management with a separate list of candidates. */
export const memberDirectoryStyles = css`
    .members-list, .candidate-list {
        display: flex;
        flex-direction: column;
        min-width: 0;
    }
    .members-list { gap: var(--space-2); }
    .member-row {
        ${memberRow}
        background: var(--glass-solid-subtle);
        border: 1px solid var(--glass-border-subtle);
    }
    .candidate-list {
        gap: var(--space-1);
        overflow-y: auto;
    }
    .candidate-row { ${candidateRow} }
    .member-row platform-user-chip, .candidate-row platform-user-chip { min-width: 0; }
`;

/** One scrollable panel for both read-only and selectable members. */
export const memberPanelStyles = css`
    .members-list {
        display: flex;
        flex-direction: column;
        gap: var(--toolbar-action-gap);
        max-height: 240px;
        overflow-y: auto;
        padding: var(--space-2);
        border: 1px solid var(--border-subtle);
        border-radius: var(--radius-md);
        background: var(--glass-solid-subtle);
    }
    .member-row {
        ${memberRow}
        padding: var(--space-1) var(--space-2);
    }
`;
