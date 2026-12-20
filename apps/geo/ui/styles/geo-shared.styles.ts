import { css } from 'lit';
import { responsiveTableStyles } from '@platform/lib/styles/shared/records.styles.js';

export const mapBadge = css`
    display: inline-block;
    padding: 1px var(--space-2);
    border-radius: var(--radius-full, 999px);
    font-size: var(--text-xs);
    background: var(--accent-subtle);
    color: var(--accent);
`;

export const geoDirectoryStyles = css`
    ${responsiveTableStyles}
    :host { container-type: inline-size; display: flex; flex-direction: column; height: 100%; min-width: 0; overflow-y: auto; }
    .breadcrumbs-wrap { flex-shrink: 0; margin-bottom: var(--space-3); }
    .card {
        min-width: 0;
        padding: var(--space-5);
        background: var(--glass-solid-subtle);
        border: 1px solid var(--glass-border-subtle);
        border-radius: var(--radius-lg);
    }
    table { width: 100%; font-size: var(--text-sm); }
    td { color: var(--text-primary); }
    .muted { color: var(--text-tertiary); }
    .pill { ${mapBadge} justify-self: start; }
    @container (max-width: 767px) {
        .card { padding: var(--space-3); }
        .card:has(.records-table) { padding-inline: 0; background: transparent; border: none; }
    }
`;
