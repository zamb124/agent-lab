/**
 * Слой platform motion.
 *
 * Motion по умолчанию сначала идёт через compositor: opacity + transform. Компоненты могут включать
 * семантические классы, но layout-свойства по умолчанию никогда не анимируются.
 */
import { css } from 'lit';

export const skeletonLine = css`
    display: block;
    height: var(--space-3);
    border-radius: var(--radius-full);
`;

/** Shared with standalone Flow UI and list renderers that omit the full platform theme. */
export const skeletonStyles = css`
    @keyframes platformSkeletonPulse {
        0% { opacity: 0.48; }
        50% { opacity: 0.82; }
        100% { opacity: 0.48; }
    }

    .motion-skeleton {
        border-radius: var(--radius-md);
        background-color: var(--glass-tint-medium);
    }

    .motion-skeleton[data-shape="line"] { ${skeletonLine} }
    .motion-skeleton[data-shape="sheet"] { border-radius: var(--radius-sm); }

    .motion-skeleton[data-shape="card"] { border-radius: var(--radius-xl); }

    .skeleton-rows,
    .skeleton-conversation {
        display: grid;
        align-content: start;
        gap: var(--space-2);
        min-width: 0;
    }
    .skeleton-rows > .motion-skeleton,
    .skeleton-conversation > .motion-skeleton { height: var(--control-height); }
    .skeleton-conversation > .motion-skeleton { border-radius: var(--radius-2xl); }
    .skeleton-conversation { gap: var(--space-3); }
    .motion-skeleton[data-shape="outgoing"] {
        justify-self: end;
        width: 46%;
        border-bottom-right-radius: var(--radius-inset);
    }
    .motion-skeleton[data-shape="incoming"] {
        width: 66%;
        border-bottom-left-radius: var(--radius-inset);
    }
    .skeleton-conversation > .motion-skeleton:nth-child(2) {
        width: 86%;
        height: calc(var(--control-height) + var(--space-5));
    }

    @media (prefers-reduced-motion: no-preference) {
        .motion-skeleton-group,
        .motion-skeleton:not(.motion-skeleton-group .motion-skeleton) {
            animation: platformSkeletonPulse var(--motion-duration-loading)
                var(--motion-ease-standard) infinite;
        }
    }
`;

export const motionStyles = css`
    ${skeletonStyles}

    @keyframes platformMotionFadeIn {
        from { opacity: 0; }
        to { opacity: 1; }
    }

    @keyframes platformMotionFadeOut {
        from { opacity: 1; }
        to { opacity: 0; }
    }

    @keyframes platformMotionEnterUp {
        from {
            opacity: 0;
            transform: translate3d(0, var(--motion-enter-offset-y), 0) scale(0.98);
        }
        to {
            opacity: 1;
            transform: translate3d(0, 0, 0) scale(1);
        }
    }

    @keyframes platformMotionExitDown {
        from {
            opacity: 1;
            transform: translate3d(0, 0, 0) scale(1);
        }
        to {
            opacity: 0;
            transform: translate3d(0, var(--motion-exit-offset-y), 0) scale(0.98);
        }
    }

    .motion-surface,
    .motion-enter,
    .motion-exit {
        backface-visibility: hidden;
        transform: translateZ(0);
    }

    .motion-contained {
        contain: layout paint style;
    }

    .motion-interactive {
        transition: var(--motion-transition-interactive);
    }

    .motion-enter {
        animation: platformMotionEnterUp var(--motion-duration-enter)
            var(--motion-ease-decelerate) both;
    }

    .motion-exit {
        animation: platformMotionExitDown var(--motion-duration-exit)
            var(--motion-ease-accelerate) both;
        pointer-events: none;
    }

    .motion-fade-in {
        animation: platformMotionFadeIn var(--motion-duration-enter)
            var(--motion-ease-decelerate) both;
    }

    .motion-fade-out {
        animation: platformMotionFadeOut var(--motion-duration-exit)
            var(--motion-ease-accelerate) both;
        pointer-events: none;
    }

    .transition-fast,
    .transition-normal,
    .transition-slow,
    .transition-spring {
        transition: var(--motion-transition-interactive);
    }

    @supports (content-visibility: auto) {
        .motion-offscreen-contained {
            content-visibility: auto;
            contain-intrinsic-size: auto var(--motion-contain-intrinsic-block-size);
        }
    }

`;

/** Applied last, including components that define an independent set of styles. */
export const reducedMotionStyles = css`
    @media (prefers-reduced-motion: reduce) {
        :host, :host::before, :host::after, *, *::before, *::after {
            animation-duration: 0s !important;
            animation-delay: 0s !important;
            animation-iteration-count: 1 !important;
            scroll-behavior: auto !important;
            transition: none !important;
        }
    }
`;

/** Floating notices, including incoming calls. Let an interrupted entrance reverse in place. */
export const notificationMotionStyles = css`
    @media (prefers-reduced-motion: no-preference) {
        :host { transition: var(--motion-transition-surface); }
        @starting-style {
            :host {
                opacity: 0;
                transform: translateY(calc(-1 * var(--motion-enter-offset-y)));
            }
        }
        :host([closing]) {
            opacity: 0;
            transform: translateY(calc(-1 * var(--motion-exit-offset-y)));
            transition-duration: var(--motion-duration-exit);
            transition-timing-function: var(--motion-ease-accelerate);
            pointer-events: none;
        }
    }
`;
