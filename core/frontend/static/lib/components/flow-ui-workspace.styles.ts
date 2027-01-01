import { css } from 'lit';

export const workspaceStyles = css`
    :host {
        position: relative; display: flex; flex: 1 1 0; min-height: 0; min-width: 0; height: 100%;
        color: var(--text-primary); font: var(--text-ui)/1.45 var(--font-sans);
        font-feature-settings: var(--font-feature-sans); letter-spacing: var(--tracking-normal);
        overflow: hidden;
    }
    * { box-sizing: border-box; }
    .work-area { flex: 1; display: flex; min-width: 0; min-height: 0; }
    aside { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
    /* The renderer shares the header's last column. Its feed starts below the
       project/resume row and spans both columns, regardless of tool count. */
    section {
        flex: 1; container-type: inline-size; min-width: 0; min-height: 0;
        display: grid; grid-template: auto auto minmax(0, 1fr) auto / minmax(0, 1fr) max-content;
    }
    section > header { grid-area: 1 / 1; z-index: 1; }
    .session-info { grid-area: 2 / 1 / 3 / -1; display: flex; flex-direction: column; min-width: 0; z-index: 1; }
    section > .context { grid-area: 4 / 1 / 5 / -1; }
    section[data-folded] ::slotted(platform-flow-ui) { --flow-ui-tools-display: none; }
    @container (min-width: 560px) {
        section[data-local] .tools { display: none; }
        section[data-local] ::slotted(platform-flow-ui) { --flow-ui-tools-display: flex; }
        :host(:not([compact-tools])) section ::slotted(platform-flow-ui[data-chrome=minimal]) {
            display: grid; grid-area: 1 / 1 / 4 / -1; grid-template: subgrid / subgrid;
            --flow-ui-tools-grid: subgrid / subgrid;
            --flow-ui-tools-padding: 0 var(--space-3) 0 var(--space-1);
            --flow-ui-tools-border: 1px solid var(--border-subtle);
        }
        :host(:not([compact-tools])) section > header { padding-inline-end: 0; }
    }
    .workspace-document {
        display: flex; flex-direction: column; min-width: 0; min-height: 0;
        position: relative; flex: none; width: var(--document-width); container-type: inline-size; background: var(--bg-primary); border-inline-start: 1px solid var(--border-subtle);
    }
    .document-divider {
        position: absolute; inset: 0 auto 0 -5px; width: 10px; z-index: 1;
        cursor: col-resize; touch-action: none;
    }
    .document-divider:is(:hover, :focus-visible, :active)::after {
        content: ''; position: absolute; inset: 0 4px; background: var(--accent);
    }
    .workspace-document[data-cover] {
        position: absolute; inset: 0; z-index: 13; width: 100%; border: none;
        padding-bottom: env(safe-area-inset-bottom);
    }
    .workspace-document:not([data-cover]) { background: var(--bg-surface); }
    .workspace-document header {
        padding-inline: var(--space-3); gap: var(--space-1);
    }
    .workspace-document header strong {
        flex: 1; min-width: 0; white-space: nowrap; text-overflow: ellipsis; overflow: hidden;
        font-size: var(--text-ui); font-weight: var(--font-semibold);
    }
    .workspace-document header :is(a,button) {
        display: inline-flex; justify-content: center; align-items: center;
        box-sizing: border-box; min-width: var(--toolbar-action-height); min-height: var(--toolbar-action-height);
        color: var(--text-primary); border-radius: var(--radius-full);
    }
    .workspace-document header :is(a,button):hover { background: var(--bg-secondary); }
    .workspace-document p { padding: var(--space-3); margin: 0; }
    .workspace-document [role=alert] { color: var(--text-primary); background: var(--bg-secondary); }
    .workspace-document platform-document-viewer-host { overflow: hidden; }
    @container (max-width: 480px) {
        .workspace-document header { gap: 0; padding-inline: var(--space-2); }
        .workspace-document header > .fu-glyph { display: none; }
        .workspace-document header:has(.document-save-close) { flex-wrap: wrap; }
        .workspace-document header:has(.document-save-close) strong { flex-basis: 100%; padding-top: var(--space-2); }
        .document-close { margin-inline-start: auto; }
    }
    aside {
        flex: none; background: var(--island-panel-bg);
        padding: 0 var(--space-3) var(--space-3); border-inline-end: 1px solid var(--island-border);
    }
    .overlay {
        position: absolute; inset: 0 auto 0 0; z-index: 12; width: min(340px, 91%);
        box-shadow: var(--glass-shadow-strong);
    }
    .shade { position: absolute; inset: 0; z-index: 11; background: var(--modal-scrim); }
    @media (prefers-reduced-motion: no-preference) {
        .overlay { transition: transform var(--motion-duration-layout) var(--motion-ease-decelerate); }
        .shade { transition: opacity var(--motion-duration-enter) var(--motion-ease-standard); }
        .overlay[data-closing] { transform: translateX(-100%); transition: transform var(--motion-duration-exit) var(--motion-ease-accelerate); }
        .shade[data-closing] { opacity: 0; }
        @starting-style {
            .overlay { transform: translateX(-100%); }
            .shade { opacity: 0; }
        }
    }
    header, .heading, .context, .context > :not(dialog), button {
        display: flex; align-items: center; gap: var(--space-2); min-width: 0;
    }
    header, .heading { min-height: 60px; flex-shrink: 0; }
    header { border-block-end: 1px solid var(--border-subtle); }
    header:is([data-session], :has(.current-project)) ::slotted([slot=toolbar]) { flex: 0 1 auto; max-width: 45%; }
    .session-title {
        flex: 1; min-width: 0; font-weight: var(--font-semibold);
        padding-inline: var(--space-3); border-inline-start: 1px solid var(--border-default);
        overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
    }
    .new-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    section header { padding-inline-end: var(--space-3); gap: var(--space-1); }
    section header:has(.toggle) { padding-inline-start: var(--space-2); }
    section header .toggle, .heading button, .group > button, .draft button, .entry .options {
        width: var(--toolbar-action-height); height: var(--toolbar-action-height);
        justify-content: center; flex: none; border-radius: var(--radius-full);
    }
    section header platform-button:not([icon-only]) { max-width: 24%; margin-inline-end: var(--space-2); }
    @media (max-width: 767px), (pointer: coarse) {
        section header .toggle, .heading button, .group > button, .draft button, .entry .options, section header platform-button[icon-only] {
            --platform-button-icon-size: var(--platform-bottom-nav-tap-target);
            min-width: var(--platform-bottom-nav-tap-target);
            min-height: var(--platform-bottom-nav-tap-target);
        }
    }
    ::slotted([slot=toolbar]) { flex: 1; min-width: 0; }
    ::slotted(platform-flow-ui) {
        grid-area: 3 / 1 / 4 / -1; min-height: 0;
        background: transparent;
        --flow-ui-page-background: var(--island-bg);
        --flow-ui-composer-bg: var(--island-composer-bg);
        --flow-ui-composer-shadow: var(--glass-shadow-medium);
        --flow-ui-border: var(--island-border);
    }
    h2, h3 { margin: 0; font-weight: var(--font-semibold); }
    h2 { flex: 1; font-size: var(--text-base); letter-spacing: -.02em; }
    h3 { padding: var(--space-5) var(--space-2) var(--space-2); font-size: var(--text-xs); color: var(--text-secondary); font-weight: var(--font-medium); }
    button {
        border: none; background: transparent; padding: var(--space-2); color: var(--text-secondary);
        border-radius: var(--radius-md); font: inherit; letter-spacing: inherit; cursor: pointer; transition: var(--motion-transition-interactive);
    }
    button:disabled { opacity: var(--opacity-disabled); cursor: default; }
    button:not(:disabled):hover { background: var(--bg-tertiary); color: var(--text-primary); }
    button:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
    img.fu-glyph { filter: var(--flow-ui-glyph-filter); }
    .fu-glyph { flex: none; }
    aside platform-button { margin-block: var(--space-1) var(--space-2); min-width: 0; }
    platform-field { --field-pill-compact-input-size: var(--text-ui); }
    .overlay platform-field { --field-pill-compact-input-size: 16px; }
    platform-field [slot=prefix] { display: inline-flex; }
    .search kbd {
        font: var(--text-xs)/1.5 var(--font-sans); color: var(--text-secondary);
        background: var(--bg-secondary); padding-inline: var(--space-1); border-radius: var(--radius-sm);
        white-space: nowrap; pointer-events: none;
    }
    .search:focus-within kbd { display: none; }
    @media (pointer: coarse) { .search kbd { display: none; } }
    .list { flex: 1; overflow: auto; overscroll-behavior: contain; scrollbar-width: thin; }
    .projects { flex: none; max-height: 37%; overflow-y: auto; scrollbar-width: thin; overscroll-behavior: contain;
        margin-top: var(--space-3); padding-bottom: var(--space-2); border-bottom: 1px solid var(--border-subtle); }
    .group, .draft { display: flex; align-items: center; }
    .group { justify-content: space-between; }
    .group h3 { padding-block: 0; }
    .draft { gap: var(--space-1); margin-bottom: var(--space-2); }
    .draft platform-field { min-width: 0; flex: 1; }
    .save { color: var(--accent); }
    .entry, .actions { display: flex; align-items: center; min-width: 0; }
    .entry > :first-child { flex: 1; }
    .entry:has(.session[aria-current]) { background: var(--accent-subtle); border-radius: var(--radius-md); }
    .actions { flex-wrap: wrap; padding: var(--space-2); border-radius: var(--radius-md);
        background: var(--bg-tertiary); font-size: var(--text-sm); overflow-wrap: anywhere; }
    .actions small, summary { color: var(--text-secondary); padding: var(--space-2); }
    summary { cursor: pointer; }
    @media (hover: hover) and (pointer: fine) {
        .entry { position: relative; }
        .entry .options { position: absolute; inset-inline-end: 0; }
        .entry:not(:hover, :focus-within) .options[aria-expanded=false] { opacity: 0; pointer-events: none; }
        .entry:is(:hover, :focus-within, :has(.options[aria-expanded=true])):has(.options) :is(time, .dot) { visibility: hidden; }
        .entry:has(.excerpt) .options { inset-block-start: 0; }
        .entry:is(:hover, :focus-within, :has(.options[aria-expanded=true])) .project:has(+ .options) { padding-inline-end: var(--toolbar-action-height); }
    }
    .project { width: 100%; text-align: start; gap: var(--space-3); min-height: var(--toolbar-action-height); }
    .project[aria-current] { color: var(--text-primary); font-weight: var(--font-semibold); }
    .project[aria-pressed=true]:not([aria-current]) { background: var(--bg-tertiary); color: var(--text-primary); }
    .dot { background: var(--accent); border-radius: 50%; width: 6px; height: 6px; margin-inline: auto var(--space-1); flex: none; }
    .count { margin: var(--space-4) var(--space-2) 0; color: var(--text-secondary); font-size: var(--text-sm); }
    .session { display: grid; grid-template-columns: minmax(0, 1fr) auto; width: 100%; min-height: var(--toolbar-action-height); text-align: start; color: var(--text-primary); }
    .resume-session {
        margin-top: var(--space-3); align-self: center; max-width: min(92%, 560px); min-height: 40px;
        padding: var(--space-2) var(--space-3); background: var(--island-panel-bg);
        border: 1px solid var(--border-subtle); border-radius: var(--radius-full);
        font-size: var(--text-sm);
    }
    header .resume-session { margin: 0; max-width: min(72%, 440px); }
    header .resume-session strong { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; max-width: 70%; }
    @container (max-width: 640px) {
        header:has(.toggle) .session-title { display: none; }
        header[data-session]:has(.toggle) ::slotted([slot=toolbar]) { flex: 1; max-width: none; }
    }
    .resume-session strong { flex: none; color: var(--text-primary); font-weight: var(--font-semibold); }
    .resume-session span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
    header .current-project { margin-inline-end: auto; }
    .current-project { align-self: center; max-width: 90%; font-size: var(--text-sm); }
    .current-project span, .project span, .session span, .context span span, .folder span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
    .session[aria-current] { color: var(--accent); font-weight: var(--font-medium); }
    .session .excerpt, .source { grid-column: 1 / -1; color: var(--text-secondary); font-size: var(--text-sm); }
    .session .excerpt { white-space: normal; overflow-wrap: anywhere; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; }
    .source { color: var(--text-secondary); font-size: var(--text-xs); }
    mark { color: var(--accent); background: var(--accent-subtle); border-radius: var(--radius-xs); }
    time { flex: none; font-size: var(--text-xs); font-variant-numeric: tabular-nums; color: var(--text-secondary); font-weight: var(--font-normal); }
    p, .more { margin: var(--space-4) var(--space-2); color: var(--text-secondary); font-size: var(--text-sm); }
    .more { margin: var(--space-2) auto; color: var(--accent); }
    .loading { margin: var(--space-5) var(--space-2); display: grid; gap: var(--space-4); }
    .loading i { height: var(--space-3); border-radius: var(--radius-sm); background: var(--bg-tertiary); }
    .loading i:nth-child(2) { width: 68%; }
    .context {
        flex: none; width: min(100% - 2 * clamp(14px, 4cqi, 40px), var(--flow-ui-feed-width)); margin: 0 auto;
        padding: 0 var(--space-2) max(var(--space-3), env(safe-area-inset-bottom));
        font-size: var(--text-sm); color: var(--text-secondary);
    }
    .context .device { flex: none; }
    @container (max-width: 680px) { .context .device { display: none; } }
    .context > button, .current-project { border-radius: var(--radius-full); }
    .context .access { flex: none; max-width: 36%; }
    .access span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .access-panel {
        width: min(420px, 92vw); max-height: 85dvh; margin: auto; padding: var(--space-4);
        color: var(--text-primary); background: var(--bg-elevated); border: 1px solid var(--border-default);
        border-radius: var(--radius-xl); box-shadow: var(--glass-shadow-strong); overflow-wrap: anywhere;
    }
    .access-panel::backdrop { background: color-mix(in srgb, var(--text-primary) 18%, transparent); }
    .access-panel p { margin: var(--space-1) 0 var(--space-3); }
    .access-panel button[aria-pressed], .access-panel .revoke {
        width: 100%; text-align: start; color: var(--text-primary); padding: var(--space-3); justify-content: space-between;
    }
    .access-panel .revoke {
        color: var(--error); margin-block-start: var(--space-2); border-block-start: 1px solid var(--border-default);
    }
    .access-panel button[aria-pressed=true] { background: var(--accent-subtle); color: var(--accent); }
    .access-panel small { display: block; font-size: var(--text-sm); color: var(--text-secondary); margin-block-start: var(--space-1); }
    .branch { margin-inline-start: auto; max-width: 30%; }
    button.branch { flex-shrink: 0; }
    .branch span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
    .folder { font-weight: var(--font-medium); color: var(--text-primary); }
    @container (max-width: 560px) {
        .resume-session {
            max-width: calc(100% - 2 * var(--space-4));
            min-height: var(--platform-bottom-nav-tap-target);
        }
        .resume-session strong { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 65%; }
        .context > button, .access-panel button { min-height: var(--platform-bottom-nav-tap-target); min-width: var(--platform-bottom-nav-tap-target); justify-content: center; }
        .context span.branch, .context button.branch span { display: none; }
        .context button.branch { flex: none; margin-inline-start: 0; }
        .context .access { margin-inline-start: auto; max-width: 46%; }
    }
    .overlay button, .overlay summary {
        min-height: var(--platform-bottom-nav-tap-target); min-width: var(--platform-bottom-nav-tap-target);
    }
    @media (pointer: coarse), (max-width: 560px) {
        aside button, aside summary, .workspace-document header :is(a, button), .access-panel button, .context button {
            min-height: var(--platform-bottom-nav-tap-target); min-width: var(--platform-bottom-nav-tap-target);
        }
        .workspace-document header platform-button { --platform-button-icon-size: var(--platform-bottom-nav-tap-target); }
        .heading button, .group button { justify-content: center; }
    }
    @container (max-width: 480px) {
        section header { min-height: 52px; }
        section header[data-session] ::slotted([slot=toolbar]) { flex: 1; max-width: none; }
        .session-title { display: none; }
        .context, .context > button, header .current-project { padding-inline: var(--space-1); gap: var(--space-1); }
        header .current-project {
            min-height: var(--platform-bottom-nav-tap-target); min-width: var(--platform-bottom-nav-tap-target);
            max-width: 39%;
        }
        .context .access > .fu-glyph:first-child { display: none; }
    }
    @container (max-width: 380px) {
        section header { padding-inline: var(--space-1); gap: 0; }
        header .current-project { max-width: 30%; }
        header .current-project .fu-glyph:last-child { display: none; }
    }
    .overlay .options, .overlay .toggle, .overlay .add, .overlay .heading button { justify-content: center; }
`;
