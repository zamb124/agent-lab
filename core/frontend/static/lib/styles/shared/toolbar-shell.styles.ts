/**
 * Toolbar pill shell — chrome row для editor/evaluation/catalog toolbars.
 * Только layout + surface; контент — слоты компонентов.
 */
import { css } from 'lit';

export const toolbarShellStyles = css`
    .toolbar-shell {
        display: flex;
        flex-wrap: wrap;
        min-width: 0;
        box-sizing: border-box;
        align-items: center;
        gap: var(--space-2);
        min-height: var(--control-height);
        padding: var(--space-2);
        border: 1px solid color-mix(in srgb, var(--border-subtle), transparent 8%);
        border-radius: var(--radius-xl);
        background: color-mix(in srgb, var(--bg-surface), transparent 4%);
        box-shadow: var(--glass-shadow-subtle);
    }

    .toolbar-shell > .toolbar-context {
        flex: 1 1 13rem;
        min-width: 0;
    }
    .toolbar-shell .toolbar-group {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: var(--space-2);
        min-width: 0;
        max-width: 100%;
    }
    .toolbar-shell > .toolbar-actions {
        margin-inline-start: auto;
        justify-content: flex-end;
    }

    .toolbar-shell--flex {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: var(--space-2);
        width: 100%;
        min-width: 0;
        box-sizing: border-box;
    }
`;
