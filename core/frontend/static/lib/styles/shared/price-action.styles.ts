import { css } from 'lit';
import { pageHeaderCommand, pageHeaderIconCommand } from './button.styles.js';

/** One surface, two independent controls. Keep the command first in reading and tab order. */
export const priceActionStyles = css`
    .price-action {
        display: inline-grid;
        grid-template-rows: auto;
        align-items: stretch;
        vertical-align: middle;
        flex: none;
        color: var(--accent);
        border-radius: var(--radius-full);
        background: linear-gradient(110deg, var(--accent-subtle), color-mix(in srgb, currentColor 5%, transparent));
        box-shadow: inset 0 0 0 1px color-mix(in srgb, currentColor 14%, transparent);
    }
    /* The wrapper receives the slot, so page-header cannot size its button directly. */
    page-header > .price-action[slot="actions"] {
        --price-target: var(--page-header-action-size);
    }
    page-header > .price-action[slot="actions"] > platform-button {
        ${pageHeaderCommand}
    }
    @container page-header (max-width: 767px) {
        page-header > .price-action[slot="actions"] > platform-button[icon]:not([icon-only]) {
            ${pageHeaderIconCommand}
        }
    }
    .price-action > :is(button, platform-button):first-child {
        grid-area: 1 / 1;
        border-radius: inherit;
        border-start-end-radius: 0;
        border-end-end-radius: 0;
    }
    .price-action > button:focus-visible { outline-offset: -3px; }
    .price-action > platform-price-chip {
        grid-area: 1 / 2;
        display: grid;
        position: relative;
        margin: 0;
        --price-chip-target: var(--price-target, var(--control-height-dense));
        min-inline-size: var(--price-chip-target);
        border-start-end-radius: inherit;
        border-end-end-radius: inherit;
    }
    .price-action > platform-price-chip::before {
        content: '';
        position: absolute;
        inset-inline-start: 0;
        inset-block: 28%;
        border-inline-start: 1px solid color-mix(in srgb, currentColor 22%, transparent);
        pointer-events: none;
    }
    .price-action > platform-price-chip::part(trigger) {
        border-radius: inherit;
        outline-offset: -3px;
    }
    .price-action > platform-price-chip::part(badge) {
        min-height: 0;
        border: 0;
        background: transparent;
    }
    .price-action > platform-price-chip::part(trigger):hover,
    .price-action > platform-price-chip::part(trigger):focus-visible {
        background: color-mix(in srgb, currentColor 9%, transparent);
    }
    @media (pointer: coarse), (hover: none) {
        .price-action:has(> platform-button[toolbar][density="compact"]) {
            --control-min-tap-target: var(--toolbar-action-height);
        }
        .price-action > :is(button, platform-button) {
            min-inline-size: var(--control-min-tap-target);
            min-block-size: var(--control-min-tap-target);
            --platform-button-icon-size: var(--control-min-tap-target);
        }
    }
`;
