/**
 * Общие стили island
 * Стили для glass-контейнеров контента и сворачиваемых панелей
 */
import { css } from 'lit';

/**
 * Host стили для platform-island компонента
 */
export const islandHostStyles = css`
    :host {
        display: block;
        flex: 1;
        min-width: 0;
        min-height: 0;
        width: 100%;
        height: 100%;
    }
`;

/**
 * Внутренние стили для island контейнера
 */
export const islandStyles = css`
    .island {
        position: relative;
        width: 100%;
        height: 100%;
        display: flex;
        flex-direction: column;
        border-radius: var(--radius-2xl);
        overflow: hidden;
        isolation: isolate;
    }

    /* Keep the frame above full-bleed canvases, without taking space from the content. */
    @media (min-width: 768px) {
        .island { box-shadow: var(--glass-shadow-medium); }
        .island::after {
            content: '';
            position: absolute;
            inset: 0;
            z-index: 2;
            pointer-events: none;
            border-radius: inherit;
            box-shadow: inset 0 0 0 1px var(--island-border), var(--glass-inner-glow-subtle);
        }
    }

    :host([master-pane]) .island { box-shadow: none; border-radius: 0; }
    :host([master-pane]) .island::after,
    :host([master-pane]) .island-surface { display: none; }

    .island-surface {
        position: absolute;
        inset: 0;
        z-index: 0;
        pointer-events: none;
        background: var(--island-bg);
        border-radius: inherit;
        transform: translate3d(0, 0, 0);
        backface-visibility: hidden;
        contain: strict;
    }

    .island-header-glow {
        position: absolute;
        top: 0;
        left: 0;
        right: 0;
        height: 120px;
        border-radius: var(--radius-2xl) var(--radius-2xl) 0 0;
        background: var(--island-header-glow);
        pointer-events: none;
    }

    .island-content {
        position: relative;
        z-index: 1;
        padding: var(--island-page-inset);
        flex: 1;
        min-height: 0;
        box-sizing: border-box;
        overflow-y: auto;
        overflow-x: hidden;
        overscroll-behavior: contain;
        contain: paint;
        -webkit-overflow-scrolling: touch;
    }

    :host([padding="none"]) .island-content {
        padding: 0;
    }

    /* ========== MOBILE FULLSCREEN ========== */
    @media (max-width: 767px) {
        .island {
            border-radius: 0;
        }

        .island-header-glow {
            display: none;
        }

        .island-content {
            display: flex;
            flex-direction: column;
        }

        :host([padding="md"]) .island-content {
            padding: var(--island-page-inset);
            padding-left: var(--platform-mobile-sticky-header-padding-left);
            padding-right: var(--platform-mobile-sticky-header-padding-right);
            padding-bottom: max(var(--island-page-inset), var(--platform-safe-bottom));
        }

        :host([padding="desktop"]) .island-content {
            padding: 0;
        }

        :host([padding="desktop"][safe-bottom]) .island-content,
        :host([padding="none"][safe-bottom]) .island-content {
            padding-bottom: var(--platform-safe-bottom);
        }
    }

    :host([content-no-scroll]) .island-content {
        overflow: hidden;
        overflow-y: hidden;
        display: flex;
        flex-direction: column;
    }

    :host([content-no-scroll]) .island-content ::slotted(*) {
        flex: 1;
        min-height: 0;
        min-width: 0;
    }

    /* ========== LOADING STATE ========== */

    .island-loading-overlay {
        position: absolute;
        inset: 0;
        z-index: 10;
        display: flex;
        align-items: center;
        justify-content: center;
        pointer-events: none;
    }

    .island-content.busy {
        opacity: 0.5;
        pointer-events: none;
    }

    @media (prefers-reduced-motion: no-preference) {
        .island-content {
            transition: opacity var(--motion-duration-micro) var(--motion-ease-standard);
        }

        .island-loading-overlay {
            animation: island-loading-in var(--motion-duration-micro) var(--motion-ease-standard);
        }
    }

    @keyframes island-loading-in {
        from { opacity: 0; }
        to { opacity: 1; }
    }
`;
