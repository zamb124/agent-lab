import {css} from 'lit';

export const messageMediaStyles = css`
    .bubble-stack:has(.media) {
        width: 380px;
        max-width: 82%;
    }
    .bubble-stack:has(sync-message-video[data-vertical], .image-wrap:only-child img[data-vertical]):not(:has(.media ~ .media)) {
        width: clamp(210px, 33.75svh, 270px);
    }
    .bubble:has(> .media) {
        width: 100%;
        border: 0;
        padding-block: 0;
    }
    .bubble:has(> .media) > :first-child:not(.media) {
        margin-top: var(--space-2);
    }
    .caption {
        display: flex;
        flex-wrap: wrap;
        align-items: baseline;
        align-self: stretch;
        gap: 0 var(--space-2);
        padding-bottom: var(--space-2);
    }
    .caption .tail-row { margin-inline-start: auto; max-width: 100%; }
    .bubble:has(> .media) > .tail-row:not(.media + .tail-row--meta-only) {
        margin-bottom: var(--space-2);
        max-width: 100%;
    }
    .media {
        align-self: stretch;
        margin-inline: calc(-1 * var(--space-3));
        overflow: hidden;
        min-width: 0;
    }
    .media:first-child {
        border-top-left-radius: inherit;
        border-top-right-radius: inherit;
    }
    .media:has(+ .tail-row--meta-only) {
        border-bottom-left-radius: inherit;
        border-bottom-right-radius: inherit;
    }
    .media + .media { margin-top: 2px; }
    .bubble:has(.media) :is(.sender, .forwarded, .reply-quote):has(+ .media) { margin-bottom: 0; }
    :host([data-own]:not([data-flash])) .bubble:has(> .media:first-child + .tail-row--meta-only) {
        box-shadow: var(--glass-shadow-subtle);
        background: transparent;
    }
    .media + :not(.media, .tail-row--meta-only),
    :not(.media) + .media { margin-top: var(--space-2); }
    .media + .tail-row--meta-only {
        position: absolute;
        bottom: var(--space-2);
        right: var(--space-2);
        margin: 0;
        padding: var(--space-1) var(--space-2);
        background: var(--media-scrim);
        border-radius: var(--radius-full);
        pointer-events: none;
    }
    .bubble .media + .tail-row--meta-only .meta {
        color: var(--media-paper);
        align-items: center;
        font-variant-numeric: tabular-nums;
    }
    .bubble:has(> .media) .meta [role="img"] { display: flex; }
    sync-message-video[active] + .tail-row--meta-only { visibility: hidden; }

    .photos {
        display: grid;
        gap: 2px;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        container-type: inline-size;
        background: var(--bg-primary);
    }
    .image-wrap {
        display: grid;
        position: relative;
        min-width: 0;
        min-height: 0;
        background: var(--media-control-bg);
        color: var(--media-paper);
        cursor: zoom-in;
    }
    .image-wrap:focus-visible {
        outline: 2px solid var(--media-paper);
        outline-offset: -4px;
    }
    .image-wrap img {
        width: 100%;
        display: block;
        object-fit: cover;
    }
    .image-wrap:only-child {
        grid-column: 1 / -1;
        min-height: 96px;
    }
    .image-wrap:only-child img {
        max-height: min(60svh, 480px);
        object-fit: contain;
    }
    .image-wrap:not(:only-child) img {
        position: absolute;
        height: 100%;
    }
    .photo-row {
        display: flex;
        grid-column: 1 / -1;
        gap: 2px;
        height: 44cqw;
    }
    .photo-row:has(> :nth-child(3)) { height: 32cqw; }
    .photo-row .image-wrap { flex: 1 1 0; }
    .photo-row .image-wrap:has(img[data-wide]) { flex-grow: 1.25; }
    .photo-row .image-wrap:has(img[data-tall]) { flex-grow: 0.8; }

    /* Three shots: a wide lead over two details, or a tall lead beside them. */
    .photos > .image-wrap:first-child:not(:only-child) { grid-column: 1 / -1; height: 50cqw; }
    .photos > .image-wrap:not(:first-child) { height: 32cqw; }
    .photos > .image-wrap:first-child:not(:only-child):has(img[data-tall]) {
        grid-column: 1;
        grid-row: span 2;
        height: auto;
    }
    .photos > .image-wrap:first-child:has(img[data-tall]) ~ .image-wrap { height: 38cqw; }
    .image-wrap:has(img[data-failed]) img { display: none; }
    .image-wrap > .unavailable { display: none; }
    .image-wrap:has(img[data-failed]) > .unavailable {
        display: grid;
        place-items: center;
        overflow-wrap: anywhere;
        text-align: center;
        padding: var(--space-1);
        font-size: var(--text-xs);
    }
`;
