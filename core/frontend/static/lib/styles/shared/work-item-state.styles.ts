import { css } from 'lit';
import { labelBadge } from './badge.styles.js';

/** Shared by task links, lists, previews and the editable state selector. */
export const workItemStateStyles = css`
    [data-state="open"] {
        --_state-color: var(--work-item-state-open);
        --_state-bg: var(--work-item-state-open-subtle);
    }
    [data-state="in_progress"] {
        --_state-color: var(--work-item-state-in_progress);
        --_state-bg: var(--work-item-state-in_progress-subtle);
    }
    [data-state="blocked"] {
        --_state-color: var(--work-item-state-blocked);
        --_state-bg: var(--work-item-state-blocked-subtle);
    }
    [data-state="done"] {
        --_state-color: var(--work-item-state-done);
        --_state-bg: var(--work-item-state-done-subtle);
    }
    [data-state="cancelled"] {
        --_state-color: var(--work-item-state-cancelled);
        --_state-bg: var(--work-item-state-cancelled-subtle);
    }
    [data-state="failed"] {
        --_state-color: var(--work-item-state-failed);
        --_state-bg: var(--work-item-state-failed-subtle);
    }
    .pill {
        ${labelBadge}
        font-weight: var(--font-medium);
    }
    .pill.kind {
        color: var(--text-secondary);
        background: var(--glass-tint-medium);
    }
    .pill[data-state] {
        color: var(--_state-color);
        background: var(--_state-bg);
    }
    .assignee-initials {
        display: inline-grid;
        place-items: center;
        flex-shrink: 0;
        width: 1.5rem;
        height: 1.5rem;
        font-size: var(--text-xs);
        font-weight: var(--font-semibold);
        color: var(--success);
        background: var(--success-bg);
        border-radius: 50%;
    }
    platform-field.status-control {
        box-sizing: border-box;
        padding-inline-start: var(--space-2);
        max-width: 12rem;
        border: 1px solid var(--border-subtle);
        background: var(--bg-secondary);
        border-radius: var(--radius-md);
    }
    .state-dot {
        box-sizing: border-box;
        display: inline-grid;
        place-items: center;
        flex: none;
        width: 1em;
        height: 1em;
        font-size: var(--text-sm);
        border: 0.125em solid currentColor;
        border-radius: 50%;
        color: var(--_state-color);
    }
    .state-dot[data-state="open"] { border-style: dashed; }
    .state-dot::before, .state-dot::after {
        grid-area: 1 / 1;
        box-sizing: border-box;
    }
    .state-dot[data-state="in_progress"]::before {
        content: '';
        width: 0.56em;
        height: 0.56em;
        border-radius: 50%;
        border-inline-end: 0.28em solid;
    }
    .state-dot[data-state="blocked"]::before {
        content: '';
        width: 0.32em;
        height: 0.4em;
        border-inline: 0.12em solid;
    }
    .state-dot[data-state="done"]::before {
        content: '';
        width: 0.46em;
        height: 0.26em;
        border-left: 0.12em solid;
        border-bottom: 0.12em solid;
        transform: translateY(-0.05em) rotate(-45deg);
    }
    .state-dot:is([data-state="cancelled"], [data-state="failed"])::before,
    .state-dot[data-state="failed"]::after {
        content: '';
        width: 0.56em;
        border-top: 0.12em solid;
        transform: rotate(-45deg);
    }
    .state-dot[data-state="failed"]::after { transform: rotate(45deg); }
`;
