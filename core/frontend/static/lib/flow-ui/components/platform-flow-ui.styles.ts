/** Shared theme is compiled into the standalone widget. */
import { statusDot } from '../../styles/shared/badge.styles.js';
import { css, unsafeCSS } from 'lit';
import { skeletonStyles } from '../../styles/shared/motion.styles.js';
import theme from '../shell/tokens.css?standalone';

export const platformFlowUIStyles = css`
        ${unsafeCSS(theme)}
        ${skeletonStyles}
        :host, .viewport {
            display: flex; flex-direction: column; min-height: 0; overflow: hidden;
        }
        :host {
            min-width: 0;
            height: 100%;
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
            --flow-ui-font-size-body: 15px; --flow-ui-font-size-hero: 18px; --flow-ui-hero-mark: 52px;
        }
        .shell {
            position: relative; flex: 1 1 0; min-height: 0; height: 100%; display: grid;
            grid-template-rows: auto minmax(0, 1fr) auto;
        }
        /* Anchor the absolute response overlay to the content row, above the connection status. */
        .shell[data-chrome="full"] > flow-ui-turn-toasts { grid-row: 2 / 3; }
        :host([data-chrome="none"]) .shell { grid-template-rows: minmax(0, 1fr); }
        :host([data-chrome="minimal"]) .shell {
            grid-area: 1 / 1 / -1 / -1;
            grid-template: var(--flow-ui-tools-grid, auto minmax(0, 1fr) / minmax(0, 1fr));
        }
        :host([data-chrome="minimal"]) .viewport { grid-area: -2 / 1 / -1 / -1; }
        .topbar {
            min-height: 52px; display: flex; align-items: center; justify-content: space-between; gap: var(--flow-ui-space-3);
            padding: 0 var(--flow-ui-space-4); border-bottom: 1px solid var(--flow-ui-border);
            background: color-mix(in srgb, var(--flow-ui-page-background) 86%, transparent);
            position: sticky; top: 0; z-index: 4; backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
        }
        :host([data-chrome="minimal"]) .topbar {
            grid-area: 1 / -2 / 2 / -1;
            position: relative; box-sizing: border-box; min-height: 0;
            padding: var(--flow-ui-tools-padding, var(--flow-ui-space-1) var(--flow-ui-space-3));
            justify-content: flex-end; border-bottom: var(--flow-ui-tools-border, 0); background: transparent; backdrop-filter: none; -webkit-backdrop-filter: none;
        }
        :host([display='drawer']) .topbar {
            cursor: grab;
            touch-action: none;
        }
        :host([display="drawer"][data-chrome="minimal"]) .topbar {
            border-bottom: 1px solid var(--flow-ui-border);
            min-height: var(--flow-ui-tap);
            padding-inline: var(--flow-ui-space-4) var(--flow-ui-space-2);
            gap: var(--flow-ui-space-2);
        }
        :host([data-chrome="minimal"]) .brand { margin-inline-end: auto; }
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
        :host(:is([display="page"], [display="drawer"])[data-chrome="minimal"]) .top-actions {
            --tool-shadow: none; --tool-border: transparent; --tool-surface: transparent;
            gap: var(--flow-ui-space-1); flex-wrap: wrap; max-width: 100%; justify-content: center;
        }
        @media (max-width: 767px) {
            :host([display="page"][data-chrome="minimal"]) .shell > .topbar {
                justify-content: center;
            }
        }
        .readonly-pill { padding: 4px 10px; border: 1px solid var(--flow-ui-border); border-radius: var(--flow-ui-radius-full); color: var(--flow-ui-muted); font-size: 11.5px; font-weight: 550; white-space: nowrap; }
        .viewport { container-type: inline-size; }
        flow-ui-page { flex: 1 1 0; min-height: 0; }
        .tool-review {
            flex: 0 1 auto; display: flex; flex-direction: column; min-height: 0; max-height: clamp(55%, 380px, 80%);
            background: var(--flow-ui-card); border-radius: var(--flow-ui-radius-xl);
            border: 1px solid color-mix(in srgb, var(--flow-ui-accent) 28%, var(--flow-ui-border));
            margin: 4px 10px 12px; box-shadow: 0 5px 18px rgb(0 0 0 / 6%); overflow: hidden;
        }
        .review-body { min-height: 0; overflow: auto; overscroll-behavior: contain; padding: 12px 15px 4px; }
        .tool-review strong { display: flex; align-items: center; gap: 7px; font-size: 14px; font-weight: 620; }
        .tool-review strong img { flex: none; filter: var(--flow-ui-glyph-filter); }
        .tool-review dl { margin: 9px 0; display: grid; grid-template-columns: fit-content(36%) minmax(0,1fr);
            gap: 6px 12px; font-size: 13px; overflow-wrap: anywhere; }
        .tool-review summary { font-size: 13px; color: var(--flow-ui-muted); cursor: pointer; }
        .tool-review dt { color: var(--flow-ui-muted); }
        .tool-review dd { margin: 0; white-space: pre-wrap; user-select: text; }
        .tool-review mark { background: color-mix(in srgb, var(--flow-ui-success) 11%, transparent);
            color: inherit; border-radius: var(--flow-ui-radius-xs); padding: 1px 3px; box-decoration-break: clone; }
        .tool-review mark[data-target] {
            color: inherit; background: color-mix(in srgb, var(--flow-ui-accent) 12%, transparent);
            font-weight: 600; white-space: pre-line;
        }
        .review-actions { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; padding: 8px 11px 11px; }
        .review-actions button {
            display: inline-flex; gap: 5px; align-items: center; justify-content: center;
            font: inherit; font-size: 13px; font-weight: 580; min-height: 38px; min-width: 0;
            border: 1px solid var(--flow-ui-border); background: transparent; padding: 6px 14px;
            color: var(--flow-ui-text); border-radius: var(--flow-ui-radius-full); cursor: pointer;
        }
        .review-actions button[data-choice="accept"] { color: var(--flow-ui-on-accent); background: var(--flow-ui-accent); border-color: transparent; }
        .review-actions button[data-danger] {
            color: var(--flow-ui-danger-text); background: var(--flow-ui-danger-fill); border-color: var(--flow-ui-danger-fill);
        }
        .review-actions button:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }
        .review-actions button:not(:disabled):hover { filter: brightness(.91); }
        .review-actions button:disabled { opacity: .58; cursor: default; }
        @container (max-width: 420px) { .review-actions button { min-height: 44px; flex: 1 1 auto; padding-inline: 8px; } }
        .input-required-banner {
            flex: 0 0 auto; display: flex; align-items: center; gap: 10px;
            width: min(100% - 32px, var(--flow-ui-feed-width)); margin: var(--flow-ui-space-3) auto 0;
            padding: 10px 14px; box-sizing: border-box; border-radius: var(--flow-ui-radius-md);
            border: 1px solid color-mix(in srgb, var(--flow-ui-info) 35%, var(--flow-ui-border));
            background: color-mix(in srgb, var(--flow-ui-info) 9%, transparent);
            color: var(--flow-ui-text); font-size: var(--flow-ui-font-size-sm); line-height: 1.45;
        }
        .input-required-banner:has(platform-work-item-badge) { flex-wrap: wrap; }
        .input-required-banner > platform-work-item-badge { flex: none; }
        .input-required-banner > span { min-width: 0; flex: 1 1 150px; }
        .input-required-banner .client-tools-waiting-icon { flex-shrink: 0; opacity: 0.85; }
        .statusbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 6px var(--flow-ui-space-4); border-top: 1px solid var(--flow-ui-border); color: var(--flow-ui-muted); font-size: 11.5px; }
        .status { display: inline-flex; align-items: center; gap: 7px; }
        .dot { ${statusDot} background: var(--flow-ui-success); box-shadow: 0 0 0 3px color-mix(in srgb, var(--flow-ui-success) 20%, transparent); }
        .dot.pending { background: var(--flow-ui-warning); box-shadow: 0 0 0 3px color-mix(in srgb, var(--flow-ui-warning) 20%, transparent); }
        .dot.error { background: var(--flow-ui-danger); box-shadow: 0 0 0 3px color-mix(in srgb, var(--flow-ui-danger) 20%, transparent); }
        /* Скелет ленты: реплика пользователя справа, два абзаца ответа слева. */
        .skeleton-conversation > .motion-skeleton { background-color: var(--flow-ui-surface-hover); }
        .skeleton-conversation { min-height: 320px; width: min(100% - 32px, var(--flow-ui-feed-width)); margin: 0 auto; padding: 28px 0; box-sizing: border-box; }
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
                box-sizing: border-box;
                padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
            }
            :host([display='drawer'][data-chrome="minimal"]) .topbar { cursor: auto; }
            @container style(--embed-compact: 1) {
                :host([display='drawer'][data-chrome="minimal"]) .shell {
                    grid-template-rows: minmax(0, 1fr);
                    & > .topbar {
                        position: absolute; inset: 0 env(safe-area-inset-right) auto auto;
                        padding: 0 6px; border-bottom: 0;
                    }
                    & > .viewport { grid-row: 1; }
                    .brand { display: none; }
                }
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
