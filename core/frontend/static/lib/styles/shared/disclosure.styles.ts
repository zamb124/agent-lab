import { css } from 'lit';

/** Native disclosure owns focus, keyboard interaction, grouping and open state. */
export const disclosureStyles = css`
    :where(details > summary) {
        border-radius: var(--radius-sm);
        box-sizing: border-box;
        display: flex;
        align-items: center;
        gap: var(--space-2, 8px);
        min-block-size: var(--control-height-compact, 36px);
        list-style: none;
        cursor: pointer;
        overflow-wrap: anywhere;
        min-inline-size: 0;
        font-weight: var(--font-medium, 500);
        -webkit-tap-highlight-color: transparent;
    }
    .disclosure-row {
        min-inline-size: 0;
        border-block-start: 1px solid var(--glass-border-medium);
    }
    .disclosure-row > summary {
        box-sizing: border-box;
        min-block-size: var(--control-height);
        padding-block: var(--space-4);
        font-size: var(--text-sm);
        line-height: var(--leading-normal);
        color: var(--text-primary);
    }
    .disclosure-row > summary:focus-visible {
        padding-inline: var(--space-2);
        margin-inline: calc(-1 * var(--space-2));
        outline-offset: -2px;
    }
    .disclosure-row[open] { padding-block-end: var(--space-4); }
    details > summary::-webkit-details-marker { display: none; }
    details > summary::after {
        content: '';
        flex: none;
        box-sizing: border-box;
        inline-size: 9px;
        block-size: 9px;
        margin-inline: auto 4px;
        border: solid currentColor;
        border-width: 0 2px 2px 0;
        border-radius: var(--radius-2xs);
        transform: translateY(-2px) rotate(45deg);
        opacity: 0.72;
    }
    details[open] > summary::after {
        transform: translateY(2px) rotate(225deg);
        opacity: 1;
    }
    details > summary:focus-visible {
        outline: 2px solid var(--accent, currentColor);
        outline-offset: -2px;
    }
    @media (hover: hover) {
        :where(details > summary:hover) {
            text-decoration: underline;
            text-underline-offset: 0.22em;
        }
    }
    @media (pointer: coarse), (hover: none) {
        details > summary { min-block-size: var(--control-min-tap-target, 48px); }
    }
    @media (prefers-reduced-motion: no-preference) {
        details > summary::after {
            transition: transform var(--motion-duration-micro, 160ms) var(--motion-ease-standard, ease-out);
        }
        details[open]::details-content {
            transition: opacity var(--motion-duration-micro, 160ms), transform var(--motion-duration-micro, 160ms);
            @starting-style { opacity: 0; transform: translateY(-4px); }
        }
    }
`;
