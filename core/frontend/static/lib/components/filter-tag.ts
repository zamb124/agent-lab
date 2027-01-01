import { css, html, type TemplateResult } from 'lit';
import { surfaceActionStyles } from '../styles/shared/button.styles.js';

export const filterGroupStyles = [surfaceActionStyles, css`
    .filter-group {
        display: flex;
        flex-wrap: wrap;
        gap: var(--toolbar-group-gap);
        min-width: 0;
    }
    .filter-group.spaced { margin-bottom: var(--space-3); }
    .filter-tag {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: var(--space-1);
        box-sizing: border-box;
        min-height: var(--toolbar-action-height);
        max-width: 100%;
        padding: var(--space-1) var(--space-3);
        border-radius: var(--radius-full);
        border: 1px solid var(--glass-border-subtle);
        background: var(--glass-solid-subtle);
        color: var(--text-secondary);
        font: inherit;
        font-size: var(--text-sm);
        font-weight: var(--font-medium);
        overflow-wrap: anywhere;
        cursor: pointer;
        transition: var(--motion-transition-colors);
    }
    .filter-tag:disabled { opacity: var(--opacity-disabled); cursor: not-allowed; }
    .filter-tag > platform-icon { flex: none; }
    .category-list {
        display: flex;
        flex-direction: column;
        gap: var(--toolbar-group-gap);
        min-width: 0;
        min-height: 0;
        overflow: auto;
    }
    .category-list > .filter-tag {
        flex: none;
        justify-content: space-between;
        text-align: start;
        min-height: max(var(--control-height), var(--toolbar-action-height));
        padding-block: var(--space-2);
        border-radius: var(--radius-md);
        border-color: transparent;
        background: transparent;
    }
    .filter-tag[aria-pressed="true"] {
        --_surface-hover: var(--selection-bg);
        --_surface-hover-border: var(--accent);
        background: var(--selection-bg);
        color: var(--selection-text);
        border-color: var(--accent);
    }
`];

/** A modal chooses its own breakpoint for switching from a sidebar to a strip. */
export const categoryStrip = css`
    flex-direction: row;
    overflow: auto hidden;
    overscroll-behavior-inline: contain;
    & > .filter-tag {
        min-height: var(--toolbar-action-height);
        max-width: none;
        padding-block: var(--space-1);
        white-space: nowrap;
        border-radius: var(--radius-full);
    }
`;

/** In-place choice of a filter or editor mode, with native keyboard and disabled behaviour. */
export function renderFilterTag(label: string | TemplateResult, selected: boolean, onSelect: () => void, disabled = false) {
    return html`<button type="button" class="filter-tag surface-action" aria-pressed=${String(selected)}
        ?disabled=${disabled} @click=${onSelect}>${label}</button>`;
}
