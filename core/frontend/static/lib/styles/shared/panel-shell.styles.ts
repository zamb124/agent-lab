/**
 * Content panel shell — island-style panel для evaluation/modals/trace viewers.
 */
import { css } from 'lit';

export const panelShellStyles = css`
    .content-panel {
        flex: 1;
        min-width: 0;
        min-height: 0;
        display: flex;
        flex-direction: column;
        border: 1px solid var(--border-subtle);
        border-radius: var(--radius-xl);
        background: var(--glass-solid-subtle);
        overflow: hidden;
    }

    .content-panel-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: var(--space-3);
        padding: var(--space-3) var(--space-4);
        border-bottom: 1px solid var(--border-subtle);
        background: linear-gradient(
            180deg,
            color-mix(in srgb, var(--glass-solid-medium), transparent 8%),
            transparent
        );
        flex-shrink: 0;
    }

    .content-panel-body {
        flex: 1;
        min-height: 0;
        overflow: auto;
    }

    .content-panel-empty {
        display: flex;
        align-items: center;
        justify-content: center;
        padding: var(--space-6);
        color: var(--text-tertiary);
        font-size: var(--text-sm);
        text-align: center;
    }
`;

/** Keep the heading and dismissal action in view while a long settings form scrolls. */
export const inspectorPanelStyles = [panelShellStyles, css`
    :host {
        display: flex;
        flex-direction: column;
        min-height: 0;
        min-width: 0;
        max-height: 100%;
    }
    .content-panel {
        background: var(--glass-solid-strong);
        box-shadow: var(--glass-shadow-strong);
    }
    .content-panel-body {
        overscroll-behavior: contain;
        padding: var(--space-4);
    }
    .content-panel-head h2, .content-panel-body h3, .content-panel-body h4 {
        margin: 0;
        font-size: var(--text-base);
        font-weight: var(--font-semibold);
        overflow-wrap: anywhere;
    }
    .content-panel-body section {
        display: flex;
        flex-direction: column;
        gap: var(--space-2);
        min-width: 0;
    }
    .content-panel-body section + section {
        margin-block-start: var(--space-4);
        border-block-start: 1px solid var(--border-subtle);
        padding-block-start: var(--space-4);
    }
    .content-panel-body h4 {
        margin-block-start: var(--space-2);
        font-size: var(--text-sm);
    }
    .content-panel-body p {
        margin: 0;
        font-size: var(--text-sm);
        line-height: 1.5;
        color: var(--text-secondary);
    }
`];

/** Both panes stay mounted so search and scroll survive navigation on phones. */
export const masterDetailStyles = css`
    :host { container: master-detail / inline-size; }
    .master-detail {
        display: grid;
        grid-template-columns: minmax(17.5rem, 22.5rem) minmax(0, 1fr);
        gap: var(--space-4);
        flex: 1;
        min-height: 0;
    }
    .master-detail > .master, .master-detail > .detail {
        min-height: 0;
        min-width: 0;
        overflow: auto;
        display: flex;
        flex-direction: column;
    }
    .master-detail .detail-back { display: none; }
    @container master-detail (max-width: 48rem) {
        .master-detail { grid-template-columns: minmax(0, 1fr); grid-template-rows: minmax(0, 1fr); }
        .master-detail[data-selected="true"] > .master,
        .master-detail[data-selected="false"] > .detail { display: none; }
        .master-detail .detail-back {
            display: flex;
            align-self: flex-start;
            margin-bottom: var(--space-2);
        }
    }
`;

/** A workspace panel can expand without unmounting an unfinished form. */
export const workspacePanelStyles = css`
    .panel-frame {
        position: relative;
        flex: 1;
        width: 100%;
        min-width: 0;
        min-height: 0;
        display: flex;
        flex-direction: column;
        overflow: hidden;
    }

    .panel-content {
        flex: 1 1 auto;
        width: 100%;
        min-width: 0;
        min-height: 0;
        display: flex;
        overflow: hidden;
    }

    .panel-content > * {
        flex: 1;
        width: 100%;
        min-width: 0;
        min-height: 0;
    }

    .panel-fullscreen-bar {
        display: flex;
        align-items: center;
        justify-content: flex-end;
        gap: var(--space-2);
    }

    .panel-frame:not(.is-fullscreen) .panel-fullscreen-bar {
        position: absolute;
        top: var(--space-2);
        right: var(--space-2);
        z-index: 8;
    }

    .panel-frame:not(.is-fullscreen) .panel-fullscreen-title {
        display: none;
    }

    .panel-frame.is-fullscreen {
        position: fixed;
        top: max(10px, env(safe-area-inset-top));
        right: max(10px, env(safe-area-inset-right));
        bottom: max(10px, env(safe-area-inset-bottom));
        left: max(10px, env(safe-area-inset-left));
        z-index: 90;
        display: grid;
        grid-template-rows: 42px minmax(0, 1fr);
        gap: var(--space-3);
        padding: var(--space-3);
        border: 1px solid var(--border-subtle);
        border-radius: var(--radius-xl);
        background: var(--bg-elevated);
        box-shadow:
            var(--glass-shadow-ultra),
            0 0 0 999vmax color-mix(in srgb, var(--bg-primary), transparent 18%);
        box-sizing: border-box;
    }

    .panel-frame.is-fullscreen .panel-fullscreen-bar {
        min-width: 0;
        justify-content: space-between;
        padding: 0 6px 0 14px;
        border: 1px solid var(--border-subtle);
        border-radius: var(--radius-lg);
        background: var(--glass-solid-subtle);
    }

    .panel-fullscreen-title {
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        color: var(--text-secondary);
        font-size: var(--text-sm);
        font-weight: var(--font-semibold);
    }
    @media (max-width: 767px) {
        .panel-frame.is-fullscreen { inset: 0; }
    }
`;

/** A full-width primary action stays reachable beside the floating assistant. */
export const panelActionStyles = css`
    .panel-actions {
        flex: none;
        display: flex;
        gap: var(--space-2);
        flex-wrap: wrap;
        align-items: center;
        padding: var(--space-3) var(--space-4);
        border-block-start: 1px solid var(--border-subtle);
        background: var(--bg-surface);
    }
    .panel-actions > platform-button:only-child { flex: 1; }
`;

/** Editable pages with actions outside the scrollable tab strip. */
export const workspaceTabStyles = css`
    :host {
        display: flex;
        align-items: center;
        gap: var(--space-1);
        min-width: 0;
        padding: var(--space-1) var(--space-3) 0;
        border-block-end: 1px solid var(--border-subtle);
        background: var(--glass-solid-medium);
    }
    [role="tablist"] {
        display: flex;
        align-items: stretch;
        min-width: 0;
        gap: var(--space-1);
        overflow-x: auto;
        overscroll-behavior-inline: contain;
    }
    [role="tab"] {
        display: inline-flex;
        align-items: center;
        gap: var(--space-2);
        padding: var(--space-2) var(--space-3);
        border-radius: var(--radius-md) var(--radius-md) 0 0;
        color: var(--text-secondary);
        font-size: var(--text-sm);
        cursor: pointer;
        white-space: nowrap;
    }
    [role="tab"]:hover, [role="tab"]:focus-within { background: var(--glass-tint-subtle); }
    [role="tab"][aria-selected="true"] {
        color: var(--text-primary);
        background: var(--bg-primary);
        box-shadow: inset 0 -2px var(--accent);
    }
    [role="tab"]:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
    [role="tab"] .start { color: var(--accent); }
    [role="tab"] .kebab, .add { color: var(--text-secondary); }
    @media (hover: hover) {
        [role="tab"]:not(:hover,:focus-within,[aria-selected="true"]) .kebab { opacity: 0; }
    }
    [role="tab"] input {
        font: inherit;
        border: 0;
        background: transparent;
        color: var(--text-primary);
        width: 14ch;
        padding: 0;
        border-block-end: 1px solid var(--accent);
    }
`;

/** Keep the canvas mounted when a narrow editor opens its palette. */
export const workspacePaletteStyles = css`
    .workspace-with-palette { container: workspace / inline-size; min-width: 0; }
    .palette-toggle, .palette-dismiss { display: none; }
    @container workspace (max-width: 767px) {
        .palette-toggle {
            display: inline-flex;
            position: absolute;
            inset: var(--space-3) auto auto var(--space-3);
            z-index: 12;
        }
        .workspace-palette:not([data-expanded]) { display: none; }
        .workspace-palette[data-expanded] {
            display: flex;
            position: absolute;
            z-index: 11;
            inset: calc(var(--control-height) + var(--space-4)) auto var(--space-2) var(--space-2);
            width: min(20rem, calc(100% - 2 * var(--space-2)));
            box-sizing: border-box;
            background: var(--glass-solid-strong);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-lg);
            box-shadow: var(--glass-shadow-strong);
            overscroll-behavior: contain;
        }
        .palette-dismiss {
            display: block;
            position: absolute;
            inset: 0;
            z-index: 10;
        }
    }
    @container workspace (max-width: 26rem) {
        .workspace-palette[data-expanded] {
            bottom: calc(var(--space-2) + var(--platform-launcher-inline-end-inset, 0px));
        }
    }
`;

/** Always keep both ends of the toolbar reachable, including with keyboard focus. */
export const floatingToolbarStyles = css`
    :host {
        position: absolute;
        bottom: var(--space-4);
        left: 50%;
        transform: translateX(-50%);
        display: flex;
        align-items: center;
        gap: var(--space-1);
        width: max-content;
        max-width: calc(100% - 2 * var(--space-3));
        box-sizing: border-box;
        overflow-x: auto;
        overscroll-behavior-inline: contain;
        scroll-padding-inline: var(--space-3);
        scrollbar-width: thin;
        padding: var(--space-1) var(--space-2);
        border-radius: var(--radius-full);
        background: var(--glass-solid-strong);
        border: 1px solid var(--glass-border-medium);
        box-shadow: var(--glass-shadow-strong);
    }
    :host > * { flex: none; }
    .divider { width: 1px; height: var(--space-5); background: var(--border-subtle); margin: 0 var(--space-1); }
    @container workspace (max-width: 767px) {
        :host {
            max-width: calc(100% - 2 * var(--space-2));
            bottom: max(var(--space-2), env(safe-area-inset-bottom));
        }
    }
`;
