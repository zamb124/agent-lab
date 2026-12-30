import { css, html, type TemplateResult } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { rowMeta, rowTitle } from '@platform/lib/styles/shared/records.styles.js';
import { formatPlatformDate, formatPlatformTime } from '@platform/lib/utils/format-platform-date.js';

interface Column<T> {
    kind: string;
    label: string;
    cell: (item: T) => string | TemplateResult;
}

export function reportTable<T>(
    label: string,
    items: readonly T[],
    key: (item: T) => string,
    columns: readonly Column<T>[],
) {
    return html`
        <div class="records-table-scroll">
            <table class="records-table" aria-label=${label}>
                <thead>
                    <tr>${columns.map(column => html`<th scope="col" class=${column.kind}>${column.label}</th>`)}</tr>
                </thead>
                <tbody>
                    ${repeat(items, key, item => html`
                        <tr>${columns.map(column => html`
                            <td class=${column.kind} data-label=${column.label}>${column.cell(item)}</td>
                        `)}</tr>
                    `)}
                </tbody>
            </table>
        </div>
    `;
}

export function reportDate(value: string | null | undefined, locale: string) {
    if (!value) return '—';
    return html`<time datetime=${value}>
        <span>${formatPlatformDate(value, locale)}</span>
        <span>${formatPlatformTime(value, locale)}</span>
    </time>`;
}

export function reportStatus(status: string, label: string, error?: string | null) {
    const badge = html`<span class="status ${status}">${label}</span>`;
    if (!error) return badge;
    return html`
        <details class="record-details">
            <summary><span>${badge}<span class="reason" title=${error}>${error}</span></span></summary>
        </details>
    `;
}

export function reportLink(name: string, hint: string, action: string, open: () => void) {
    return html`
        <button type="button" class="identity" @click=${open} title=${`${name} · ${hint}`}
            aria-label=${`${action} · ${name} · ${hint}`}>
            <span class="name" dir="auto">${name}</span>
            <span class="meta" dir="auto">${hint}</span>
        </button>
    `;
}

export const crawlTableStyles = css`
    .records-table {
        font-size: var(--text-sm);
        font-variant-numeric: tabular-nums;
        background: var(--bg-surface);
    }
    .records-table th {
        box-sizing: border-box;
        white-space: nowrap;
        text-transform: none;
    }
    .records-table th.state { width: 21%; }
    .records-table th.date { width: 18%; }
    .records-table th.transport { width: 7rem; }
    .records-table th.enrichment { width: 16%; }
    .records-table tr:has(.enrichment) th.state { width: 16%; }
    .records-table tr:has(.enrichment) .identity:not(:is(:hover, :focus-visible)) .name { color: var(--text-primary); }
    .records-table tr:has(.enrichment) th.date { width: 15%; }
    .records-table th.record-controls { width: 8rem; }
    .records-table th.number { width: 14%; }
    .records-table th.started { width: 23%; }
    .records-table :is(.record-controls, .number) { text-align: end; }
    .records-table td { padding-block: var(--space-2); overflow-wrap: normal; }
    .records-table time { display: flex; flex-wrap: wrap; gap: 0 var(--space-2); }
    time span { white-space: nowrap; }
    time span + span { color: var(--text-tertiary); }
    .identity {
        display: block;
        width: 100%;
        min-width: 0;
        text-align: start;
        font: inherit;
        cursor: pointer;
        background: transparent;
        border: 0;
        padding: 0;
        border-radius: var(--radius-sm);
        min-height: var(--control-height);
    }
    .records-table .primary .name { color: var(--accent); }
    .name { ${rowTitle} display: block; font-weight: var(--font-semibold); }
    .meta, .reason { ${rowMeta} display: block; margin-top: var(--space-1); }
    .identity:is(:hover, :focus-visible) .name { color: var(--accent); text-decoration: underline; }
    .identity:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
    .status {
        display: inline-flex;
        align-items: center;
        gap: var(--space-2);
        font-size: var(--text-xs);
        font-weight: var(--font-medium);
        white-space: nowrap;
        color: var(--text-secondary);
        background: var(--glass-tint-subtle);
        padding: var(--space-1) var(--space-2);
        border-radius: var(--radius-full);
        transition: background var(--motion-duration-layout), color var(--motion-duration-layout);
    }
    .status::before {
        content: '';
        width: calc(var(--space-1) * 1.5);
        height: calc(var(--space-1) * 1.5);
        background: currentColor;
        border-radius: var(--radius-full);
    }
    .status:is(.active, .indexed, .completed) { color: var(--success); background: var(--success-bg); }
    .status:is(.failed, .error, .blocked) { color: var(--error); background: var(--error-bg); }
    .status:is(.fetching, .running) { color: var(--accent); background: var(--selection-bg); }
    .status.pending { color: var(--warning); background: var(--warning-bg); }
    .record-details summary { padding: 0; width: fit-content; max-width: 100%; }
    .record-details summary > span { min-width: 0; }
    .record-details[open] .reason { white-space: normal; overflow-wrap: anywhere; user-select: text; }
    .records-table .record-actions { flex-wrap: nowrap; gap: var(--space-1); }
    .number { color: var(--text-primary); }
    .number .errors { color: var(--error); }
    .trigger { ${rowMeta} display: block; margin-top: var(--space-1); }

    @container crawl-report (min-width: 768px) and (max-width: 1020px) {
        .records-table :is(th, td) { padding-inline: var(--space-2); }
        .records-table th.date, .records-table tr:has(.enrichment) th.date { width: 8.5rem; }
        .records-table th.transport { width: 5.5rem; }
        .records-table th.enrichment { width: 16%; }
        .records-table th.record-controls { width: 7.5rem; }
        .records-table th.number { width: 15%; }
    }
    @container crawl-report (max-width: 767px) {
        .records-table { background: transparent; }
        .records-table tr {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            align-items: center;
            column-gap: var(--space-2);
            padding: var(--space-3);
        }
        .records-table td { align-self: start; grid-template-columns: minmax(0, 1fr); gap: var(--space-1); }
        .records-table td:is(.primary, .state, .started, .record-controls) { display: block; }
        .records-table td:is(.primary, .state, .started, .record-controls)::before { display: none; }
        .records-table td:is(.primary, .started) { grid-column: 1 / -1; padding-block: 0; }
        .records-table tr:has(.record-controls) .primary { padding-inline-end: calc(2 * var(--control-min-tap-target) + var(--space-2)); }
        .records-table td.record-controls {
            align-self: center;
            grid-row: 1;
            grid-column: 1 / -1;
            justify-self: end;
            width: auto;
            padding: 0;
        }
        .records-table td.primary { grid-row: 1; }
        .records-table td.state { grid-column: 1 / -1; }
        .records-table tr:has(.transport) .date {
            grid-column: 1 / -1;
            display: flex;
            gap: var(--space-2);
            flex-wrap: wrap;
        }
        .records-table td.number { text-align: start; }
        .records-table .date, .records-table .transport, .records-table .enrichment,
        .records-table .number { border-top: 1px solid var(--border-subtle); }
        .records-table td::before { overflow-wrap: normal; }
        .record-details summary { justify-content: flex-start; }
        .record-details .reason { display: inline; margin-inline-start: var(--space-2); }
        .record-details[open] .reason { display: block; margin-inline: 0; }
    }
    @media (pointer: coarse), (hover: none) {
        .identity { min-height: var(--control-min-tap-target); }
    }
    @media (prefers-reduced-motion: reduce) { .status { transition: none; } }
`;
