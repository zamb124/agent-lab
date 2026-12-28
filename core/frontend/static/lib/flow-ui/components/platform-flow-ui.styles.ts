/** Shared theme is compiled into the standalone widget. */
import { css, unsafeCSS } from 'lit';
import { skeletonStyles } from '../../styles/shared/motion.styles.js';
import theme from '../shell/tokens.css?standalone';

export const platformFlowUIStyles = css`
        ${unsafeCSS(theme)}
        ${skeletonStyles}
        :host {
            display: flex;
            flex-direction: column;
            min-width: 0;
            min-height: 0;
            height: 100%;
            overflow: hidden;
            color: var(--flow-ui-text);
            font-family: var(--font-sans);
            font-feature-settings: var(--font-feature-sans);
            font-optical-sizing: auto;
            letter-spacing: var(--tracking-normal);
            font-size: var(--flow-ui-font-size-body);
            line-height: var(--flow-ui-line-height);
            -webkit-font-smoothing: antialiased;
            scrollbar-width: thin;
            scrollbar-color: color-mix(in srgb, var(--flow-ui-text) 22%, transparent) transparent;
            background: var(--flow-ui-page-background, var(--bg-primary));
        }
        :host([display='drawer']) {
            --flow-ui-font-size-body: 15px;
            --flow-ui-font-size-hero: 18px;
            --flow-ui-hero-mark: 52px;
        }
        .shell {
            position: relative;
            flex: 1 1 0;
            min-height: 0;
            height: 100%;
            display: grid;
            grid-template-rows: auto minmax(0, 1fr) auto;
        }
        /* Anchor the absolute response overlay to the content row, above the connection status. */
        .shell[data-chrome="full"] > flow-ui-turn-toasts { grid-row: 2 / 3; }
        /* Overlay controls leave the viewport in the first grid row. */
        :host(:is([data-chrome="minimal"], [data-chrome="none"])) {
            .shell { grid-template-rows: minmax(0, 1fr); }
            .viewport { grid-row: 1; height: 100%; }
        }
        .topbar {
            min-height: 52px; display: flex; align-items: center; justify-content: space-between; gap: var(--flow-ui-space-3);
            padding: 0 var(--flow-ui-space-4); border-bottom: 1px solid var(--flow-ui-border);
            background: color-mix(in srgb, var(--flow-ui-page-background) 86%, transparent);
            position: sticky; top: 0; z-index: 4; backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
        }
        :host(:is([data-chrome="minimal"], [data-chrome="none"])) .topbar {
            min-height: 0; justify-content: flex-end; border-bottom: 0; background: transparent; backdrop-filter: none; -webkit-backdrop-filter: none;
            position: absolute; inset: 10px 12px auto auto; padding: 0; pointer-events: none;
            z-index: 5;
        }
        :host(:is([data-chrome="minimal"], [data-chrome="none"])) .top-actions { pointer-events: auto; }
        :host([data-chrome="minimal"]:is([display="page"], [display="panel"])) .shell:has(> .topbar),
        :host([data-chrome="minimal"]) .shell:has(flow-ui-files-panel, flow-ui-memory-brains) {
            grid-template-rows: auto minmax(0, 1fr);
            & > .topbar {
                position: relative; inset: auto; box-sizing: border-box; min-height: var(--flow-ui-tools-height, 0px);
                padding: var(--flow-ui-space-1) var(--flow-ui-space-3);
                padding-inline-start: var(--flow-ui-tools-inset, var(--flow-ui-space-3));
            }
            & > .viewport { grid-row: 2; }
        }
        :host([display='drawer']) .topbar {
            cursor: grab;
            touch-action: none;
            pointer-events: auto;
        }
        .topbar[part="tools"]:not(:has(flow-ui-skills[open])) { display: var(--flow-ui-tools-display, flex); }
        .brand { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 0 1 auto; overflow: hidden; font-weight: 650; font-size: 14px; letter-spacing: -.01em; color: var(--flow-ui-heading); }
        .brand-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; flex: 0 1 auto; }
        .mark {
            width: 28px; height: 28px; border-radius: 50%; flex-shrink: 0;
            display: grid; place-items: center;
            background: var(--flow-ui-logo-disc-bg, #0c0c0f);
            border: 1px solid var(--flow-ui-logo-disc-border, rgba(255, 255, 255, 0.14));
            box-shadow: var(--flow-ui-logo-disc-shadow);
            /* overflow visible: disc shadow must paint outside the mark. */
            overflow: visible;
        }
        .mark img { width: 18px; height: 18px; object-fit: contain; display: block; }
        nav { display: flex; gap: 4px; overflow: auto; padding: 2px; scrollbar-width: none; }
        nav button {
            border: 0; background: transparent; color: var(--flow-ui-muted); padding: 6px 12px; border-radius: var(--flow-ui-radius-full);
            font: inherit; font-size: var(--flow-ui-font-size-sm); font-weight: 550; white-space: nowrap; cursor: pointer; transition: var(--flow-ui-transition);
        }
        nav button:hover { color: var(--flow-ui-text); background: var(--flow-ui-surface-hover); }
        nav button[aria-current="page"] { color: var(--flow-ui-text); background: var(--flow-ui-accent-muted); }
        nav button:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }
        .top-actions { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
        :host([display="page"][data-chrome="minimal"]) .top-actions {
            --tool-shadow: none; --tool-border: transparent; --tool-surface: transparent;
            gap: var(--flow-ui-space-1); flex-wrap: wrap; max-width: 100%; justify-content: center;
        }
        @media (max-width: 767px) {
            :host([display="page"][data-chrome="minimal"]) .shell > .topbar {
                justify-content: center;
            }
        }
        .readonly-pill { padding: 4px 10px; border: 1px solid var(--flow-ui-border); border-radius: var(--flow-ui-radius-full); color: var(--flow-ui-muted); font-size: 11.5px; font-weight: 550; white-space: nowrap; }
        .viewport {
            min-height: 0;
            overflow: hidden;
            container-type: inline-size;
            display: flex;
            flex-direction: column;
        }
        flow-ui-page { flex: 1 1 0; min-height: 0; }
        .input-required-banner {
            flex: 0 0 auto;
            display: flex;
            align-items: center;
            gap: 10px;
            width: min(100% - 32px, var(--flow-ui-feed-width));
            margin: var(--flow-ui-space-3) auto 0;
            padding: 10px 14px;
            box-sizing: border-box;
            border-radius: var(--flow-ui-radius-md);
            border: 1px solid color-mix(in srgb, var(--flow-ui-info) 35%, var(--flow-ui-border));
            background: color-mix(in srgb, var(--flow-ui-info) 9%, transparent);
            color: var(--flow-ui-text);
            font-size: var(--flow-ui-font-size-sm);
            line-height: 1.45;
        }
        .input-required-banner:has(platform-work-item-badge) { flex-wrap: wrap; }
        .input-required-banner > platform-work-item-badge { flex: none; }
        .input-required-banner > span { min-width: 0; flex: 1 1 150px; }
        .input-required-banner .client-tools-waiting-icon { flex-shrink: 0; opacity: 0.85; }
        .statusbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 6px var(--flow-ui-space-4); border-top: 1px solid var(--flow-ui-border); color: var(--flow-ui-muted); font-size: 11.5px; }
        .status { display: inline-flex; align-items: center; gap: 7px; }
        .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--flow-ui-success); box-shadow: 0 0 0 3px color-mix(in srgb, var(--flow-ui-success) 20%, transparent); }
        .dot.pending { background: var(--flow-ui-warning); box-shadow: 0 0 0 3px color-mix(in srgb, var(--flow-ui-warning) 20%, transparent); }
        .dot.error { background: var(--flow-ui-danger); box-shadow: 0 0 0 3px color-mix(in srgb, var(--flow-ui-danger) 20%, transparent); }
        /* Скелет ленты: реплика пользователя справа, два абзаца ответа слева. */
        .skeleton { min-height: 320px; width: min(100% - 32px, var(--flow-ui-feed-width)); margin: 0 auto; padding: 28px 0; box-sizing: border-box; display: grid; align-content: start; gap: 14px; }
        .skeleton .motion-skeleton { height: 44px; border-radius: var(--flow-ui-radius-xl); background-color: var(--flow-ui-surface-hover); }
        .skeleton .motion-skeleton:first-child { width: 42%; justify-self: end; }
        .skeleton .motion-skeleton:nth-child(2) { width: 88%; height: 64px; border-radius: var(--flow-ui-radius-md); }
        .skeleton .motion-skeleton:nth-child(3) { width: 64%; height: 40px; border-radius: var(--flow-ui-radius-md); }
        /*
         * Drawer/panel: never put box-shadow on the same box as overflow:hidden.
         * Chromium/WebKit then paint dark triangular nicks in the rounded corners.
         * Shadow stays on :host; content clips on .shell with matching radius.
         */
        :host([display="panel"]), :host([display="drawer"]) {
            border-radius: var(--flow-ui-radius-2xl);
            overflow: visible;
            box-shadow: var(--flow-ui-panel-shadow);
            background: var(--flow-ui-page-background);
        }
        @media (max-width: 520px), (pointer: coarse) and (max-height: 520px) {
            :host([display='drawer']) { --flow-ui-font-size-body: 16px; }
            :host([display='drawer'][data-chrome="minimal"]) .shell {
                grid-template-rows: auto minmax(0, 1fr);
                box-sizing: border-box;
                padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
            }
            :host([display='drawer'][data-chrome="minimal"]) .topbar {
                position: relative; inset: auto; padding: 6px 10px 0; cursor: auto;
            }
            :host([display='drawer'][data-chrome="minimal"]) .viewport { grid-row: 2; }
            @container style(--embed-compact: 1) {
                :host([display='drawer'][data-chrome="minimal"]) .shell {
                    grid-template-rows: minmax(0, 1fr);
                }
                :host([display='drawer'][data-chrome="minimal"]) .topbar {
                    position: absolute; inset: 0 env(safe-area-inset-right) auto auto; padding: 0 6px;
                }
                :host([display='drawer'][data-chrome="minimal"]) .viewport { grid-row: 1; }
            }
        }
        :host([display="inline"]) {
            border-radius: var(--flow-ui-radius-lg);
            overflow: visible;
            background: var(--flow-ui-page-background);
        }
        :host(:is([display="panel"], [display="drawer"], [display="inline"])) .shell {
            border-radius: inherit;
            overflow: hidden;
        }
        /* The canvas owns scrolling for documents. Grow the shell with its contents. */
        :host(:is([editing], [data-fit='document'])),
        :host(:is([editing], [data-fit='document'])) :is(.shell, .viewport, flow-ui-page) {
            height: auto;
            min-height: 0;
            flex: none;
            overflow: visible;
        }
        @media (prefers-reduced-motion: reduce) { nav button { transition: none; } }
        @media (max-width: 680px) {
            .topbar:has(> .brand) { flex-wrap: wrap; padding-block: 6px; }
            .brand + nav { order: 3; width: 100%; }
            nav button { min-height: 44px; }
            .readonly-pill { display: none; }
        }
`;
