/**
 * Shared styles for @var: / @state: / brace decorations and hover tooltips
 * in CodeMirror editors (markdown + variable-input).
 */
import { css } from 'lit';

export const variableRefsStyles = css`
    .cm-variable-required,
    .cm-variable-optional,
    .cm-variable-interface,
    .cm-ref-var,
    .cm-ref-state { font-weight: var(--font-medium); }

    .cm-variable-required,
    .cm-loop-var { color: var(--text-purple); }
    .cm-loop-var { font-style: italic; }
    .cm-variable-optional { color: var(--success); }
    .cm-variable-default { color: var(--accent-active); }
    .cm-variable-interface { color: var(--text-blue); }
    .cm-for-keyword { color: var(--warning); font-weight: var(--font-semibold); }
    .cm-ref-var { color: var(--text-pink); }
    .cm-ref-state { color: var(--warning); }

    .cm-variable-undefined {
        color: var(--error);
        text-decoration: wavy underline;
        text-underline-offset: 3px;
    }

    .cm-tooltip {
        background: var(--glass-solid-strong) !important;
        border: 1px solid var(--border-default) !important;
        border-radius: var(--radius-md) !important;
        box-shadow: var(--glass-shadow-medium) !important;
        padding: var(--space-2) var(--space-3) !important;
        font-family: var(--font-sans) !important;
        font-size: var(--text-sm) !important;
        color: var(--text-primary) !important;
        max-width: 300px !important;
    }

    .variable-tooltip {
        display: flex;
        flex-direction: column;
        gap: var(--space-1);
    }

    .variable-tooltip-name {
        font-weight: var(--font-semibold);
        color: var(--accent);
    }

    .variable-tooltip-value {
        font-family: var(--font-mono);
        font-size: var(--text-xs);
        color: var(--text-secondary);
        word-break: break-all;
    }

    .variable-tooltip-undefined {
        color: var(--error);
        font-style: italic;
    }
`;
