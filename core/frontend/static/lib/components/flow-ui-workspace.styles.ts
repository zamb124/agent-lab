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
    aside, section { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
    section { flex: 1; container-type: inline-size; --bar-height: 60px; }
    /* The desktop header shares its row with the existing minimal toolbar.
       Additional controls wrap inside the toolbar, above the scrolling feed. */
    @container (min-width: 560px) {
        section[data-joined] > header {
            position: relative; z-index: 6; pointer-events: none; padding-inline-end: min(45%, 290px);
        }
        section[data-joined] > header > * { pointer-events: auto; }
        section[data-joined] ::slotted(platform-flow-ui[data-chrome=minimal]) {
            margin-block-start: calc(-1 * var(--bar-height));
            --flow-ui-tools-height: var(--bar-height);
            --flow-ui-tools-inset: max(55%, 100% - 290px);
        }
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
    section[data-joined] + .workspace-document { background: var(--bg-surface); }
    .workspace-document header {
        padding-inline: var(--space-3); gap: var(--space-1);
    }
    .workspace-document header strong {
        flex: 1; min-width: 0; white-space: nowrap; text-overflow: ellipsis; overflow: hidden;
        font-size: var(--text-ui); font-weight: var(--font-semibold);
    }
    .workspace-document header :is(a,button) {
        display: inline-flex; justify-content: center; align-items: center;
        min-width: 40px; min-height: 40px; color: var(--text-primary); border-radius: var(--radius-md);
    }
    .workspace-document header :is(a,button):hover { background: var(--bg-secondary); }
    .workspace-document p { padding: var(--space-3); margin: 0; }
    .workspace-document [role=alert] { color: var(--text-primary); background: var(--bg-secondary); }
    .workspace-document platform-document-viewer-host { overflow: hidden; }
    @container (max-width: 480px) {
        section[data-joined] + .workspace-document { background: var(--bg-surface); }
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
    header, .heading { min-height: var(--bar-height, 60px); flex-shrink: 0; }
    header { border-block-end: 1px solid var(--border-subtle); }
    header:is([data-session], :has(.current-project)) ::slotted([slot=toolbar]) { flex: 0 1 auto; max-width: 45%; }
    .session-title {
        flex: 1; min-width: 0; font-weight: var(--font-semibold);
        padding-inline: var(--space-3); border-inline-start: 1px solid var(--border-default);
        overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
    }
    .new-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    header:has(.toggle) { padding-inline: var(--space-2); gap: var(--space-1); }
    section header .toggle, section header platform-button {
        --platform-button-icon-size: var(--platform-bottom-nav-tap-target);
        min-width: var(--platform-bottom-nav-tap-target);
        min-height: var(--platform-bottom-nav-tap-target);
        justify-content: center;
    }
    ::slotted([slot=toolbar]) { flex: 1; min-width: 0; }
    ::slotted(platform-flow-ui) {
        flex: 1 1 0; min-height: 0;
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
    .options { justify-content: center; min-width: 34px; min-height: 36px; }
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
        .entry:is(:hover, :focus-within, :has(.options[aria-expanded=true])) .project:has(+ .options) { padding-inline-end: 38px; }
    }
    .project { width: 100%; text-align: start; gap: var(--space-3); min-height: 38px; }
    .project[aria-current] { color: var(--text-primary); font-weight: var(--font-semibold); }
    .project[aria-pressed=true]:not([aria-current]) { background: var(--bg-tertiary); color: var(--text-primary); }
    .dot { background: var(--accent); border-radius: 50%; width: 6px; height: 6px; margin-inline: auto var(--space-1); flex: none; }
    .count { margin: var(--space-4) var(--space-2) 0; color: var(--text-secondary); font-size: var(--text-sm); }
    .session { display: grid; grid-template-columns: minmax(0, 1fr) auto; width: 100%; min-height: 38px; text-align: start; color: var(--text-primary); }
    .resume-session {
        margin-top: var(--space-3); align-self: center; max-width: min(92%, 560px); min-height: 40px;
        padding: var(--space-2) var(--space-3); background: var(--island-panel-bg);
        border: 1px solid var(--border-subtle); border-radius: var(--radius-full);
        font-size: var(--text-sm);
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
    mark { color: var(--accent); background: var(--accent-subtle); border-radius: var(--radius-sm); }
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
    .repository { width: min(650px, 94vw); overflow: auto; overscroll-behavior: contain; }
    .repository .revision { display: flex; align-items: center; gap: var(--space-2); margin-top: var(--space-3); }
    .repository code { margin-inline-start: auto; color: var(--text-secondary); }
    .repository pre {
        max-height: 32dvh; margin: var(--space-2) 0; overflow: auto; background: var(--bg-secondary);
        padding: var(--space-3); border-radius: var(--radius-md); font: var(--text-sm)/1.55 var(--font-mono);
    }
    .repo-heading, .repo-tools, .repo-file summary { display: flex; align-items: center; gap: var(--space-2); }
    .repo-tools { gap: var(--space-1); }
    .repository button { flex: none; inline-size: 34px; block-size: 34px; padding: 0; justify-content: center; }
    .repo-path { color: var(--text-secondary); flex: 1; min-width: 0; }
    .repository [data-action=repo-confirm], .repository [data-action=repo-change] {
        background: var(--accent-subtle); color: var(--accent);
    }
    .repository [data-action=repo-restore]:hover { background: color-mix(in srgb, var(--error) 12%, transparent); }
    .repo-confirm { display: flex; gap: var(--space-2); align-items: center;
        padding: var(--space-2); background: var(--bg-secondary); border-radius: var(--radius-md); }
    .repository :is(.repo-confirm,.repo-action) p { margin: 0; flex: 1; }
    .repo-heading { color: var(--text-secondary); padding-block: var(--space-3); }
    .repo-file { position: relative; border-block-start: 1px solid var(--border-subtle); }
    .repo-file .file-tools { position: absolute; inset-inline-end: 0; top: 2px; }
    .repo-file summary { min-height: 38px; padding-block: 0; color: var(--text-primary); font-weight: var(--font-medium); }
    .repo-file:has(.file-tools) summary { margin-inline-end: 40px; }
    .repo-file:has([data-action=repo-transfer]) summary { margin-inline-end: 80px; }
    @media (pointer: coarse), (max-width: 560px) {
        .repository button { inline-size: var(--platform-bottom-nav-tap-target); block-size: var(--platform-bottom-nav-tap-target); }
        .repo-file summary { min-height: 48px; }
        .repo-file:has(.file-tools) summary { margin-inline-end: 48px; }
        .repo-file:has([data-action=repo-transfer]) summary { margin-inline-end: 96px; }
    }
    .repo-file summary:hover { background: var(--bg-secondary); border-radius: var(--radius-md); }
    .repo-file summary span:first-child { flex: 1; min-width: 0; }
    .repo-file summary span:not(:first-child) { font: var(--text-sm) var(--font-mono); }
    .repo-file .added, .repo-done { color: var(--success); }
    .repo-file .removed { color: var(--error); }
    .repo-file .hunk { color: var(--text-secondary); }
    .repo-file pre { padding-inline: 0; tab-size: 4; }
    .repo-file pre span { display: block; width: max-content; min-width: 100%; padding-inline: var(--space-3); }
    .repo-file pre :is(.added,.removed) { background: color-mix(in srgb, currentColor 9%, transparent); }
    .repo-bar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
        margin-top: var(--space-2); padding: var(--space-1); background: var(--bg-secondary); border-radius: var(--radius-md); }
    .hunk-block { background: var(--bg-secondary); margin-bottom: var(--space-2); border-radius: var(--radius-md); }
    .hunk-block pre { margin: 0; padding-top: 0; border-radius: 0 0 var(--radius-md) var(--radius-md); }
    .repo-tools.hunk-tools { flex-wrap: wrap; background: var(--bg-secondary); border-radius: var(--radius-md); }
    .repo-tools.hunk-tools button { inline-size: auto; gap: var(--space-1); padding-inline: var(--space-2); font-size: var(--text-sm); }
    .repo-tools.hunk-tools code { flex: 1; min-width: 0; padding-inline: var(--space-2); }
    .repo-form { display: grid; gap: var(--space-2); padding-block: var(--space-3); }
    .repo-form platform-field, .repo-form p { min-width: 0; }
    .repo-form .repo-confirm { align-items: stretch; flex-direction: column; padding: var(--space-3); }
    .repo-form .repo-tools { justify-content: flex-end; }
    .repo-form small { line-height: 1.5; }
    .repository .repo-url { display: block; user-select: text; color: var(--accent); }
    .repo-action { display: flex; align-items: center; gap: var(--space-3); border-block-start: 1px solid var(--border-subtle); margin-top: var(--space-4); padding-top: var(--space-3); }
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
        .context .access > .fu-glyph:first-child { display: none; }
    }
    .overlay .options, .overlay .toggle, .overlay .add, .overlay .heading button { justify-content: center; }
`;
