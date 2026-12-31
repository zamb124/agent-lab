/** Стили ``<flow-ui-drawer>``: launcher-кластер, панель, resize-handle, mobile fullscreen. */

import { MOBILE_MAX_WIDTH_PX } from '../../utils/viewport-breakpoints.js';
import { css } from 'lit';

export const flowUIDrawerStyles = css`
        :host {
            position: fixed;
            z-index: 2147483000;
        }
        :host([data-drawer-gestures='on']) {
            inset: 0;
            pointer-events: none;
        }
        :host(:not([data-drawer-gestures='on'])) {
            inset: auto 22px calc(22px + var(--drawer-bottom-inset, 0px)) auto;
        }
        :host(:not([data-drawer-gestures='on'])[data-embed-position='bottom-left']) {
            inset: auto auto calc(22px + var(--drawer-bottom-inset, 0px)) 22px;
        }
        .launcher {
            position: relative;
            width: 58px; height: 58px; padding: 0; border: 1px solid var(--flow-ui-logo-disc-border, rgba(255, 255, 255, 0.18));
            border-radius: 50%; cursor: pointer; display: grid; place-items: center;
            background: var(--flow-ui-logo-disc-bg, linear-gradient(145deg, rgba(32, 32, 42, 0.92) 0%, rgba(12, 12, 15, 0.94) 100%));
            backdrop-filter: blur(12px) saturate(1.4);
            -webkit-backdrop-filter: blur(12px) saturate(1.4);
            box-shadow: var(
                --flow-ui-logo-disc-shadow,
                0 1px 0 rgba(255, 255, 255, 0.12) inset,
                0 14px 36px rgba(0, 0, 0, 0.42),
                0 4px 12px rgba(0, 0, 0, 0.28),
                0 0 28px color-mix(in srgb, var(--flow-ui-accent, #8b8cf5) 22%, transparent)
            );
            overflow: visible;
            touch-action: none;
            pointer-events: auto;
            transition: transform 160ms cubic-bezier(0.22, 1, 0.36, 1),
                        box-shadow 160ms cubic-bezier(0.22, 1, 0.36, 1),
                        border-color 160ms cubic-bezier(0.22, 1, 0.36, 1);
            animation: flowUILauncherPopIn var(--motion-duration-enter, 180ms) var(--motion-ease-decelerate, cubic-bezier(0.22, 1, 0.36, 1)) backwards;
        }
        @keyframes flowUILauncherPopIn {
            from { opacity: 0; transform: scale(0.94); }
            to { opacity: 1; transform: scale(1); }
        }
        @media (hover: hover) and (width > ${MOBILE_MAX_WIDTH_PX}px) {
                .launcher:hover {
                    transform: scale(1.08);
                    border-color: var(--flow-ui-logo-disc-border-hover, rgba(255, 255, 255, 0.3));
                    box-shadow: var(
                        --flow-ui-logo-disc-shadow-hover,
                        0 1px 0 rgba(255, 255, 255, 0.14) inset,
                        0 18px 44px rgba(0, 0, 0, 0.46),
                        0 6px 16px rgba(0, 0, 0, 0.3),
                        0 0 40px color-mix(in srgb, var(--flow-ui-accent, #8b8cf5) 38%, transparent)
                    );
                }
        }
        .launcher:active {
            transform: scale(0.96);
            transition-duration: 90ms;
        }
        .launcher:focus-visible {
            outline: var(--flow-ui-focus-outline);
        }
        .launcher__close {
            position: absolute;
            left: 50%; top: 50%;
            margin: -10px 0 0 -10px;
            width: 20px; height: 20px;
            opacity: 0;
            transform: scale(0.5) rotate(-90deg);
            transition: opacity 180ms ease, transform 180ms cubic-bezier(0.22, 1, 0.36, 1);
            pointer-events: none;
        }
        .launcher__close::before,
        .launcher__close::after {
            content: '';
            position: absolute;
            left: 50%; top: 50%;
            width: 18px; height: 2.5px;
            border-radius: var(--flow-ui-radius-2xs);
            background: var(--flow-ui-logo-disc-fg, #ffffff);
            transform: translate(-50%, -50%) rotate(45deg);
        }
        .launcher__close::after {
            transform: translate(-50%, -50%) rotate(-45deg);
        }
        .launcher img {
            transition: opacity 180ms ease, transform 180ms cubic-bezier(0.22, 1, 0.36, 1);
        }
        :host([open]) .launcher img {
            opacity: 0;
            transform: scale(0.5) rotate(90deg);
        }
        :host([open]) .launcher .launcher__close {
            opacity: 1;
            transform: scale(1) rotate(0deg);
        }
        :host([data-drawer-gestures='on']) .launcher {
            position: absolute;
        }
        :host([data-drawer-dragging='move']) .launcher,
        :host([data-drawer-dragging='move']) .panel {
            cursor: grabbing;
        }
        .launcher img {
            width: 34px; height: 34px; object-fit: contain; display: block; pointer-events: none;
            filter: drop-shadow(0 2px 6px rgba(0, 0, 0, 0.35));
        }
        .panel {
            position: absolute; right: 0; bottom: 70px; width: min(430px, calc(100vw - 24px));
            height: min(720px, calc(100vh - 110px)); transform-origin: bottom right;
            transition: opacity .26s cubic-bezier(0.22, 1, 0.36, 1), transform .26s cubic-bezier(0.22, 1.2, 0.36, 1);
            display: flex;
            flex-direction: column;
            min-height: 0;
            overflow: visible;
            border-radius: var(--flow-ui-radius-2xl, var(--radius-2xl));
            pointer-events: auto;
        }
        :host([data-drawer-gestures='on']) .panel {
            right: auto;
            bottom: auto;
            width: var(--drawer-panel-width);
            height: var(--drawer-panel-height);
        }
        :host([data-embed-position='bottom-left']:not([data-drawer-gestures='on'])) .panel {
            right: auto; left: 0; transform-origin: bottom left;
        }
        :host(:not([open])) .panel {
            opacity: 0; transform: translateY(16px) scale(.96); pointer-events: none;
            /* visibility — единственный способ выключить hit-testing поддерева:
               потомки с pointer-events:auto (topbar, кнопки) переоткрывают его
               внутри pointer-events:none родителя, visibility им не перебить. */
            visibility: hidden;
            transition: opacity .16s cubic-bezier(0.4, 0, 1, 1), transform .16s cubic-bezier(0.4, 0, 1, 1), visibility 0s linear .16s;
        }
        :host([expanded][open]) {
            inset: 0;
            pointer-events: none;
        }
        :host([expanded][open]) .panel {
            position: fixed;
            inset: 0;
            right: 0;
            left: 0;
            bottom: 0;
            width: 100vw;
            top: var(--embed-top, 0px);
            height: var(--embed-height, 100dvh);
            max-width: none;
            max-height: none;
            border-radius: 0;
            transform: none;
            pointer-events: auto;
        }
        :host([expanded][open]) platform-flow-ui {
            border-radius: 0;
        }
        :host([expanded][open]) .launcher,
        :host([expanded][open]) .resize-handle {
            display: none;
        }
        platform-flow-ui {
            flex: 1 1 0;
            min-height: 0;
            height: 100%;
            border: 1px solid var(--flow-ui-border, rgba(149, 163, 194, 0.2));
            border-radius: var(--flow-ui-radius-2xl, var(--radius-2xl));
        }
        .resize-handle {
            position: absolute;
            right: 2px;
            bottom: 2px;
            width: 18px;
            height: 18px;
            padding: 0;
            border: 0;
            cursor: nwse-resize;
            background: transparent;
            z-index: 2;
            touch-action: none;
            pointer-events: auto;
        }
        .resize-handle::before {
            content: '';
            position: absolute;
            right: 3px;
            bottom: 3px;
            width: 14px;
            height: 14px;
            border: solid var(--flow-ui-muted, rgba(149, 163, 194, 0.7));
            border-width: 0 2px 2px 0;
            border-bottom-right-radius: var(--flow-ui-radius-full);
        }
        :host(:not([open])) .resize-handle,
        :host(:not([data-drawer-gestures='on'])) .resize-handle {
            display: none;
        }
        @media (max-width: ${MOBILE_MAX_WIDTH_PX}px), (pointer: coarse) and (max-height: 520px) {
            :host { inset: auto 10px calc(10px + var(--drawer-bottom-inset, 0px)) 10px; pointer-events: none; }
            :host([open]) .launcher, .resize-handle { display: none; }
            .panel {
                position: fixed;
                inset: var(--embed-top, 0px) 0 auto;
                width: 100vw;
                height: var(--embed-height, 100dvh);
                border-radius: 0;
                overscroll-behavior: contain;
            }
            platform-flow-ui { border: none; border-radius: 0; }
        }
        @media (prefers-reduced-motion: reduce) {
            .panel { transition: none; }
            .launcher {
                transition: none;
                animation: none;
            }
            .launcher img,
            .launcher__close { transition: none; }
        }
    `;
