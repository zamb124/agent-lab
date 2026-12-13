import { css } from 'lit';

export const workspaceStyles = css`
    :host {
        position: relative; display: flex; flex: 1 1 0; min-height: 0; min-width: 0; height: 100%;
        color: var(--text-primary); font: var(--text-ui)/1.45 var(--font-sans);
        font-feature-settings: var(--font-feature-sans); letter-spacing: var(--tracking-normal);
        background: var(--bg-primary); overflow: hidden;
    }
    * { box-sizing: border-box; }
    aside, section { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
    section { flex: 1; container-type: inline-size; }
    aside {
        width: clamp(284px, 26%, 332px); background: var(--bg-secondary);
        padding: 0 var(--space-3) var(--space-3); border-inline-end: 1px solid var(--border-subtle);
    }
    .overlay {
        position: absolute; inset: 0 auto 0 0; z-index: 12; width: min(340px, 91%);
        box-shadow: var(--glass-shadow-strong);
    }
    .shade { position: absolute; inset: 0; z-index: 11; background: color-mix(in srgb, var(--text-primary) 16%, transparent); }
    header, .heading, .context, .context > *, button {
        display: flex; align-items: center; gap: var(--space-2); min-width: 0;
    }
    header, .heading { min-height: 54px; flex-shrink: 0; }
    header:has(.toggle) { padding-inline-start: var(--space-2); gap: var(--space-1); }
    ::slotted([slot=toolbar]) { flex: 1; min-width: 0; }
    ::slotted(platform-flow-ui) { flex: 1 1 0; min-height: 0; }
    h2, h3 { margin: 0; font-weight: var(--font-semibold); }
    h2 { flex: 1; font-size: var(--text-base); letter-spacing: -.02em; }
    h3 { padding: var(--space-5) var(--space-2) var(--space-2); font-size: var(--text-xs); color: var(--text-tertiary); }
    button {
        border: none; background: transparent; padding: var(--space-2); color: var(--text-secondary);
        border-radius: var(--radius-md); font: inherit; letter-spacing: inherit; cursor: pointer; transition: var(--motion-transition-interactive);
    }
    button:disabled { opacity: var(--opacity-disabled); cursor: default; }
    button:not(:disabled):hover { background: var(--bg-tertiary); color: var(--text-primary); }
    button:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
    img.fu-glyph { filter: var(--flow-ui-glyph-filter); }
    .fu-glyph { flex: none; }
    aside platform-button { margin-block: var(--space-1) var(--space-3); }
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
    .project { width: 100%; text-align: start; gap: var(--space-3); min-height: 38px; }
    .project[aria-pressed=true] { color: var(--text-primary); background: var(--bg-tertiary); font-weight: var(--font-medium); }
    .dot { background: var(--accent); border-radius: 50%; width: 6px; height: 6px; margin-inline: auto var(--space-1); flex: none; }
    .count { margin: var(--space-4) var(--space-2) 0; color: var(--text-secondary); font-size: var(--text-sm); }
    .session { display: grid; grid-template-columns: minmax(0, 1fr) auto; width: 100%; min-height: 38px; text-align: start; color: var(--text-primary); }
    .current-project { align-self: center; max-width: 90%; font-size: var(--text-sm); }
    .current-project span, .project span, .session span, .context span span, .folder span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
    .session[aria-current] { background: var(--accent-subtle); color: var(--accent); font-weight: var(--font-medium); }
    .session .excerpt, .source { grid-column: 1 / -1; color: var(--text-secondary); font-size: var(--text-sm); }
    .session .excerpt { white-space: normal; overflow-wrap: anywhere; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; }
    .source { color: var(--text-tertiary); font-size: var(--text-xs); }
    mark { color: var(--accent); background: var(--accent-subtle); border-radius: var(--radius-sm); }
    time { flex: none; font-size: var(--text-xs); font-variant-numeric: tabular-nums; color: var(--text-tertiary); }
    p, .more { margin: var(--space-4) var(--space-2); color: var(--text-secondary); font-size: var(--text-sm); }
    .more { margin: var(--space-2) auto; color: var(--accent); }
    .loading { margin: var(--space-5) var(--space-2); display: grid; gap: var(--space-4); }
    .loading i { height: var(--space-3); border-radius: var(--radius-sm); background: var(--bg-tertiary); }
    .loading i:nth-child(2) { width: 68%; }
    .context {
        flex: none; width: min(100% - 24px, var(--flow-ui-feed-width)); margin: 0 auto;
        padding: 0 var(--space-2) max(var(--space-3), env(safe-area-inset-bottom));
        font-size: var(--text-sm); color: var(--text-secondary);
    }
    .context .device { flex: none; }
    .branch { margin-inline-start: auto; max-width: 30%; }
    .folder { font-weight: var(--font-medium); color: var(--text-primary); }
    @container (max-width: 560px) {
        .context .device { display: none; }
        .folder, .toggle { min-height: 44px; }
    }
    .overlay button { min-height: 44px; }
`;
