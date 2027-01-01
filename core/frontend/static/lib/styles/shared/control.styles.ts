import { css } from 'lit';

/** Geometry for single-line native controls in forms and inline editors. */
const nativeControl = css`
    box-sizing: border-box;
    min-height: var(--_native-height);

    @media (pointer: coarse), (hover: none) {
        min-height: max(var(--control-min-tap-target), var(--_native-height));
    }
`;

export const compactControl = css`
    --_native-height: var(--control-height-compact);
    border-radius: var(--control-radius-compact);
    ${nativeControl}
`;

export const denseControl = css`
    --_native-height: var(--control-height-dense);
    border-radius: var(--control-radius-dense);
    ${nativeControl}
`;

export const flushSegmentGroup = css`
    padding: 0;
    border: 0;
    box-shadow: inset 0 0 0 1px var(--border-subtle);
`;

/** Shared by platform-segmented-control and tablists with their own keyboard semantics. */
export const segmentGroup = css`
    display: inline-flex;
    align-items: stretch;
    box-sizing: border-box;
    min-width: 0;
    max-width: 100%;
    gap: var(--toolbar-action-gap);
    padding: 3px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-full);
    background: var(--glass-solid-subtle);

    @media (max-width: 767px), (pointer: coarse), (hover: none) {
        ${flushSegmentGroup}
    }
`;

export const segmentButton = css`
    box-sizing: border-box;
    border: none;
    border-radius: inherit;
    min-height: var(--segment-height, var(--control-height-compact));
    @media (max-width: 767px), (pointer: coarse), (hover: none) {
        min-height: var(--toolbar-action-height);
    }
    padding: 0 var(--space-3);
    background: transparent;
    color: var(--text-secondary);
    font: inherit;
    font-size: var(--text-sm);
    font-weight: var(--font-medium);
    cursor: pointer;
`;

export const selectedSegment = css`
    color: var(--accent);
    background-color: var(--_fill, var(--accent-subtle));
    box-shadow: inset 0 0 0 1px var(--_line, color-mix(in srgb, var(--accent) 24%, transparent)), var(--platform-btn-edge);
`;

/** The thumb travels the difference between track width and height in either direction. */
export const switchTrack = css`
    --_track-width: var(--control-height);
    --_track-height: 26px;
    --_travel: calc(var(--_track-width) - var(--_track-height));
    position: relative;
    flex: none;
    width: var(--_track-width);
    height: var(--_track-height);
    border-radius: var(--radius-full);
    background: var(--control-border);
    transition: var(--motion-transition-colors);

    &:dir(rtl) { --_travel: calc(var(--_track-height) - var(--_track-width)); }
    &::after {
        content: '';
        position: absolute;
        inset-block: 3px;
        inset-inline-start: 3px;
        aspect-ratio: 1;
        border-radius: 50%;
        background: var(--switch-thumb);
        box-shadow: var(--glass-shadow-subtle);
        transition: transform var(--motion-duration-micro) ease;
    }

    @media (prefers-reduced-motion: reduce) {
        &, &::after { transition: none; }
    }
    @media (forced-colors: active) {
        &, &::after { outline: 1px solid ButtonText; }
    }
`;

export const smallSwitchTrack = css`
    --_track-width: var(--control-height-compact);
    --_track-height: 20px;
`;

export const checkedSwitchTrack = css`
    background: var(--_switch-accent, var(--accent));
    &::after {
        background: var(--_switch-on-accent, var(--text-on-accent));
        transform: translateX(var(--_travel));
    }
`;

export const switchTarget = css`
    @media (pointer: coarse), (hover: none) {
        min-width: var(--control-min-tap-target);
        min-height: var(--control-min-tap-target);
    }
`;
