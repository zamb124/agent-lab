import { css } from 'lit';
import { compactGraphPanel } from './networkle-shared.styles.js';

/** Панели поверх обоих полотен. Вложенные действия используют состояния .btn платформы. */
export const graphFrame = css`
    box-sizing: border-box;
    background: var(--glass-solid-medium);
    border: 1px solid var(--glass-border-subtle);
    box-shadow: var(--glass-shadow-subtle);
`;

export const graphSurface = css`
    ${graphFrame}
    border-radius: var(--radius-lg);
`;

export const graphControls = css`
    .btn.graph-action {
        flex: none;
        width: var(--graph-action-size, var(--control-height-dense));
        min-height: var(--graph-action-size, var(--control-height-dense));
        padding: 0;
        border-radius: var(--radius-full);
        pointer-events: auto;
    }
    .btn.graph-action:focus-visible { outline-offset: -2px; }
    .btn.graph-action:is([aria-pressed="true"], [aria-expanded="true"][aria-controls]) {
        color: var(--accent);
        background-color: var(--accent-subtle);
        box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 24%, transparent), var(--platform-btn-edge);
    }
    .btn.graph-action[hidden] { display: none; }
`;

export const graphControlSizes = css`
    --graph-action-size: var(--control-height-dense);
    --graph-bar-height: var(--control-height-compact);
    @media (pointer: coarse), (hover: none) {
        --graph-action-size: var(--control-min-tap-target);
        --graph-bar-height: calc(var(--control-min-tap-target) + var(--space-2));
    }
    ${compactGraphPanel(css`
        --graph-action-size: var(--platform-bottom-nav-tap-target);
        --graph-bar-height: var(--platform-bottom-nav-tap-target);
    `)}
`;

export const graphSlider = css`
    .slider {
        margin: 0;
        background: transparent;
        border-radius: var(--radius-full);
        cursor: pointer;
    }
    @supports selector(input::-webkit-slider-thumb) {
        .slider { appearance: none; }
    }
    .slider::-webkit-slider-runnable-track {
        height: 4px;
        border-radius: var(--radius-full);
        background: var(--graph-track, transparent);
    }
    .slider::-webkit-slider-thumb {
        pointer-events: auto;
        appearance: none;
        width: 16px;
        height: 16px;
        margin-top: -6px;
        border-radius: 50%;
        background: var(--accent);
        border: 2px solid var(--glass-solid-medium);
        box-shadow: var(--glass-shadow-medium);
    }
`;
