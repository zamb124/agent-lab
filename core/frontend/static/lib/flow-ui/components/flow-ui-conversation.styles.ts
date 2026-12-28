/**
 * Лента и композер блока ``conversation``. Колонка чтения по центру; ответ без коробки,
 * реплика пользователя — нейтральный пузырь справа. Токены ``--flow-ui-*`` только.
 */

import { css } from 'lit';

export const conversationStyles = css`
    :host {
        --feed-inset: clamp(14px, 4cqi, 40px);
        display: flex; flex-direction: column; min-height: 0; height: 100%;
    }
    :host([composer-only]) { height: auto; flex: none; }
    :host([editing]) { height: auto; min-height: 280px; }
    .task-feed {
        flex: 1 1 0; min-height: 0; overflow: auto; overscroll-behavior: contain;
        display: flex; flex-direction: column;
        padding: var(--flow-ui-space-6) max(var(--feed-inset), calc((100% - var(--flow-ui-feed-width)) / 2)) var(--flow-ui-space-3);
        scrollbar-gutter: stable;
    }
    .turns { display: flex; flex: 1 0 auto; flex-direction: column; gap: var(--flow-ui-space-8); }
    :host([data-empty]:not([editing])) .task-feed { container: welcome / size; }
    :host([editing]) .task-feed {
        flex: 1 1 auto; min-height: 160px; overflow: visible; scrollbar-gutter: auto;
    }
    .greeting {
        display: grid; justify-items: center; text-align: center; gap: 14px;
        margin: auto 0; padding: 28px 12px 36px; color: var(--flow-ui-text);
    }
    :host([editing]) .greeting { margin: 12px 0 20px; }
    .greeting-mark {
        width: var(--flow-ui-hero-mark, 64px); height: var(--flow-ui-hero-mark, 64px);
        border-radius: 50%; object-fit: contain; display: block;
        background: var(--flow-ui-logo-disc-bg, #0c0c0f);
        border: 1px solid var(--flow-ui-logo-disc-border, rgba(255, 255, 255, 0.14));
        box-shadow: var(--flow-ui-logo-disc-shadow);
        padding: 10px; box-sizing: border-box;
    }
    .greeting-title {
        margin: 0; font-size: var(--flow-ui-font-size-hero, 22px); font-weight: 650;
        letter-spacing: -.02em; line-height: var(--flow-ui-line-height-tight, 1.3);
        color: var(--flow-ui-heading); text-wrap: balance; overflow-wrap: anywhere;
    }
    .greeting[data-start] { gap: var(--flow-ui-space-6); }
    .greeting[data-start] .greeting-title {
        font-size: clamp(24px, 4cqi, 32px); font-weight: 550; letter-spacing: -.035em;
    }
    .greeting[data-start] .greeting-mark {
        width: 52px; height: 52px; padding: var(--flow-ui-space-1);
    }
    .greeting .fu-prompts button {
        display: inline-flex; align-items: center; gap: 8px; min-height: var(--flow-ui-tap); max-width: 100%;
        overflow-wrap: anywhere; text-align: start;
    }
    .greeting .fu-glyph { flex: none; filter: var(--flow-ui-glyph-filter); }
    @container (max-width: 520px) {
        .greeting[data-personal] {
            min-width: 0; padding-inline: var(--flow-ui-space-1); gap: var(--flow-ui-space-3);
            .greeting-mark {
                width: 68px; height: 68px; padding: var(--flow-ui-space-2);
                box-shadow: 0 0 52px var(--flow-ui-accent-muted);
            }
            p { font-size: 15px; line-height: 1.45; text-wrap: balance; }
            .fu-prompts { display: grid; grid-template-columns: minmax(0, 1fr); width: min(100%, 360px); margin-top: var(--flow-ui-space-3); }
            button {
                min-height: 52px; padding: var(--flow-ui-space-3) var(--flow-ui-space-4); gap: var(--flow-ui-space-3);
                font-size: 15px; font-weight: 500; border-radius: var(--flow-ui-radius-lg); justify-content: flex-start;
            }
            button::after {
                content: ''; width: 6px; height: 6px; flex: none; margin-inline-start: auto;
                border: solid var(--flow-ui-muted); border-width: 1.5px 1.5px 0 0; transform: rotate(45deg);
            }
            button:active { background: var(--flow-ui-accent-muted); border-color: var(--flow-ui-accent); }
        }
        .greeting[data-start] .greeting-title { font-size: clamp(24px, 7cqi, 32px); font-weight: 600; margin: var(--flow-ui-space-1) 0; }
    }
    @container welcome (max-height: 210px) {
        .greeting[data-personal] .greeting-mark { display: none; }
        .greeting[data-start] .greeting-title { font-size: var(--flow-ui-font-size-hero, 22px); }
    }
    .greeting p {
        margin: 0; max-width: 36em; text-wrap: pretty; overflow-wrap: anywhere; font-size: var(--flow-ui-font-size-body, 15px);
        line-height: var(--flow-ui-line-height, 1.6); color: var(--flow-ui-text-secondary);
    }
    .task { display: flex; flex-direction: column; gap: var(--flow-ui-space-3); width: 100%; }
    .task:not(:has(> *)) { display: none; }
    .agent-byline {
        display: flex; align-items: center; gap: var(--flow-ui-space-2);
        font-size: var(--flow-ui-font-size-sm); font-weight: 600; color: var(--flow-ui-heading);
        overflow-wrap: anywhere;
    }
    .agent-byline img {
        width: 26px; height: 26px; flex: none; object-fit: contain; border-radius: 50%;
        background: var(--flow-ui-logo-disc-bg);
    }
    .task > :is(.user, .files) + .agent-byline { margin-block-start: var(--flow-ui-space-4); }
    .bubble { max-width: min(78%, 620px); padding: 10px 16px; line-height: var(--flow-ui-line-height, 1.6); overflow-wrap: anywhere; }
    .bubble.user {
        align-self: flex-end; max-width: 86%; box-sizing: border-box; white-space: pre-wrap;
        padding: var(--flow-ui-space-3) var(--flow-ui-space-4);
        background: var(--flow-ui-user-bubble); color: var(--flow-ui-user-bubble-text);
        border-radius: 20px 20px 6px 20px;
    }
    @container (max-width: 520px) {
        .task { --flow-ui-font-size-body: 15px; font-size: var(--flow-ui-font-size-body); gap: var(--flow-ui-space-2); }
        .bubble.user { max-width: 95%; }
    }
    .bubble.assistant {
        align-self: stretch; max-width: 100%; padding: 2px 0 0;
        background: transparent; border: 0; color: var(--flow-ui-text);
        border-radius: 0;
    }
    .bubble.operator {
        align-self: flex-start; max-width: min(78%, 620px);
        padding: 10px 16px; border-radius: 20px 20px 20px 6px;
        background: var(--flow-ui-card); color: var(--flow-ui-text);
        border: 1px solid color-mix(in srgb, var(--flow-ui-accent) 35%, var(--flow-ui-border));
    }
    .bubble.error {
        align-self: flex-start; max-width: min(78%, 620px);
        padding: 10px 14px; border-radius: var(--flow-ui-radius-lg, 16px);
        background: color-mix(in srgb, var(--flow-ui-danger) 10%, transparent);
        color: var(--flow-ui-danger);
        border: 1px solid color-mix(in srgb, var(--flow-ui-danger) 32%, transparent);
    }
    .interrupt-card {
        align-self: flex-start; max-width: min(78%, 620px);
        display: grid; gap: 10px; padding: 14px 16px;
        border-radius: var(--flow-ui-radius-lg, 16px);
        border: 1px solid color-mix(in srgb, var(--flow-ui-accent) 35%, var(--flow-ui-border));
        background: var(--flow-ui-interrupt-bg);
        color: var(--flow-ui-text); font-size: var(--flow-ui-font-size-body, 15px);
        line-height: var(--flow-ui-line-height, 1.6);
    }
    .author { font-size: var(--flow-ui-font-size-xs, 12px); font-weight: 600; color: var(--flow-ui-muted); margin-bottom: 6px; }
    .assistant-response { color: inherit; }
    .cards { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--flow-ui-space-3); }
    .files { display: flex; flex-wrap: wrap; gap: 6px; }
    .files.user { align-self: flex-end; justify-content: flex-end; }
    .composer .files { width: 100%; max-height: min(140px, 20dvh); overflow-y: auto; overscroll-behavior: contain; }
    .composer-file-chip {
        max-width: 100%; box-sizing: border-box; overflow-wrap: anywhere;
        display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px;
        border-radius: var(--flow-ui-radius-full, 9999px); font-size: var(--flow-ui-font-size-xs, 12px);
        background: var(--flow-ui-card); color: var(--flow-ui-text); border: 1px solid var(--flow-ui-border);
    }
    button.composer-file-chip { cursor: pointer; min-height: var(--flow-ui-tap); font-family: inherit; }
    button.composer-file-chip:hover { background: var(--flow-ui-surface-hover); }
    .composer-file-chip .fu-glyph { flex: none; filter: var(--flow-ui-glyph-filter); }
    .composer-file-chip button {
        flex: none; min-width: 28px; min-height: 28px;
        border: 0; background: transparent; color: inherit; cursor: pointer; padding: 0;
        display: inline-grid; place-items: center;
    }
    .bubble.question { border-inline-start: 2px solid var(--flow-ui-accent); padding-inline-start: var(--flow-ui-space-3); box-sizing: border-box; }
    .memory-sources .entity-name {
        display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
        gap: 0 var(--flow-ui-space-3); min-height: 36px; overflow-wrap: anywhere;
        color: var(--flow-ui-text); text-decoration: none; font-weight: 500;
    }
    .memory-sources small { color: var(--flow-ui-text-secondary); font-size: var(--flow-ui-font-size-xs); font-weight: 400; }
    @container (max-width: 480px) {
        .memory-sources .entity-name {
            flex-direction: column; align-items: flex-start; justify-content: center;
            padding-block: var(--flow-ui-space-1); line-height: 1.45;
        }
    }
    .memory-sources a:focus-visible { outline: var(--flow-ui-focus-outline); }
    .memory-sources a:hover { color: var(--flow-ui-accent); }
    .memory-sources summary { cursor: pointer; font-weight: 500; }
    .memory-sources summary:hover { color: var(--flow-ui-accent); }
    @media (pointer: coarse), (max-width: 520px) {
        .memory-sources .entity-name { min-height: var(--flow-ui-tap); }
    }
    .bubble-observability-actions {
        display: flex; align-items: center; flex-wrap: wrap; gap: 2px;
        margin-block-start: calc(var(--flow-ui-space-1) - var(--flow-ui-space-3)); margin-inline-start: -6px;
        opacity: 1; transition: opacity 160ms ease;
    }
    @media (hover: hover) and (pointer: fine) {
        .task:not(:hover, :focus-within) .bubble-observability-actions { opacity: 0; }
    }
    .msg-action {
        width: 32px; height: 32px; padding: 0; margin: 0; border: 0; flex: none;
        border-radius: 8px; background: transparent; color: var(--flow-ui-muted);
        display: inline-grid; place-items: center; cursor: pointer;
        transition: background-color 120ms ease, color 120ms ease;
    }
    .msg-action:hover {
        color: var(--flow-ui-text); background: color-mix(in srgb, var(--flow-ui-text) 8%, transparent);
    }
    .msg-action:active {
        background: color-mix(in srgb, var(--flow-ui-text) 12%, transparent);
    }
    .msg-action:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }
    .msg-action .fu-glyph { display: block; }
    .copy-btn[data-copied] { color: var(--flow-ui-success); }
    .composer {
        position: relative;
        flex: 0 0 auto; width: min(100% - 2 * var(--feed-inset), var(--flow-ui-feed-width));
        box-sizing: border-box; margin: var(--flow-ui-space-1) auto var(--flow-ui-space-3); padding: 10px 12px 10px 16px;
        display: flex; flex-direction: column; gap: 6px;
        border-radius: var(--flow-ui-radius-xl);
        border: 1px solid var(--flow-ui-border);
        background: var(--flow-ui-composer-bg);
        box-shadow: var(--flow-ui-composer-shadow);
        transition: var(--flow-ui-transition);
    }
    .composer:focus-within, .composer[data-drop-active] {
        border-color: var(--flow-ui-focus-border);
        box-shadow: var(--flow-ui-field-ring), var(--flow-ui-composer-shadow);
    }
    @media (forced-colors: active) { .composer:focus-within { outline: 2px solid Highlight; } }
    .composer[data-drop-active] { background: var(--flow-ui-accent-muted); }
    .composer-drop-hint {
        position: absolute; inset: 0; z-index: 1; pointer-events: none;
        display: grid; place-items: center; border-radius: inherit;
        padding: 12px; text-align: center;
        background: color-mix(in srgb, var(--flow-ui-accent-muted) 85%, transparent);
        color: var(--flow-ui-accent); font-size: var(--flow-ui-font-size-sm, 13px); font-weight: 550;
    }
    .offline-note { color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-sm); line-height: 1.4; }
    .attachment-note {
        display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
        column-gap: 8px; padding: 4px 10px; border-radius: var(--flow-ui-radius-lg);
        background: var(--flow-ui-accent-muted); color: var(--flow-ui-text);
        font-size: var(--flow-ui-font-size-sm); line-height: 1.4;
    }
    .attachment-note span { flex: 1 1 180px; padding-top: 4px; }
    .attachment-note button {
        min-height: var(--flow-ui-tap); padding: 0; border: 0; background: transparent;
        color: var(--flow-ui-accent); font: inherit; font-weight: 600; cursor: pointer;
    }
    .attachment-note button:hover { text-decoration: underline; }
    .attachment-note button:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }
    .composer textarea {
        width: 100%; min-height: 24px; max-height: min(200px, 32dvh); border: 0;
        background: transparent; color: var(--flow-ui-text); font: inherit;
        line-height: 1.5; outline: none; padding: 4px 0 2px;
    }
    @media (max-width: 520px), (pointer: coarse) {
        .composer textarea { font-size: max(16px, 1em); max-height: min(160px, calc(var(--embed-height, 100dvh) * .28)); }
        .composer .icon-btn, .composer flow-ui-task-controls::part(control), .task .msg-action { width: var(--flow-ui-tap); height: var(--flow-ui-tap); }
        .task-feed { padding-block: var(--flow-ui-space-2); scrollbar-gutter: auto; }
        .composer .composer-file-chip { padding: 0 0 0 12px; gap: 0; }
        .composer-file-chip button { width: var(--flow-ui-tap); height: var(--flow-ui-tap); border-radius: 50%; }
        .composer { padding: 8px 10px 8px 14px; margin-bottom: 10px; }
        .greeting { padding: 12px 4px 20px; gap: 12px; }
    }
    @media (max-width: 767px) {
        .composer:where([data-inline-actions]) {
            flex-direction: row;
            flex-wrap: wrap;
            align-items: flex-end;
            margin-bottom: var(--flow-ui-space-2);
            padding: 4px 4px 4px 12px;
            gap: 4px;
        }
        .composer:where([data-inline-actions]) textarea {
            flex: 1 1 104px;
            min-width: 0;
            min-height: var(--flow-ui-tap);
            font-size: max(16px, 1em);
            padding-block: var(--flow-ui-space-3);
        }
        .composer[data-inline-actions] .actions .spacer { display: none; }
        .composer[data-inline-actions] :is(.files, .error, .attachment-note, .offline-note) {
            flex: 1 0 100%;
            min-width: 0;
        }
    }
    @container style(--embed-compact: 1) {
        .composer {
            order: -1; flex-direction: row; flex-wrap: wrap; align-items: center;
            width: calc(100% - 180px); margin: 0 auto 0 8px; padding: 0 4px 0 12px; gap: 4px;
            border-radius: 18px; transition: none;
        }
        .composer textarea { flex: 1; min-width: 80px; min-height: 24px; max-height: 38px; padding: 0; }
        .composer .actions { flex: none; }
        .composer .files, .composer .error, .composer .offline-note { order: 1; }
        .composer .offline-note { flex-basis: 100%; }
    }
    .composer textarea::placeholder { color: var(--flow-ui-muted); }
    .composer .actions { display: flex; align-items: center; gap: 2px; }
    .composer .actions .spacer { flex: 1 1 auto; min-width: 8px; }
    .composer flow-ui-model-picker { max-width: 230px; min-width: 0; margin-left: 4px; }
    .icon-btn {
        width: 34px; height: 34px; border-radius: 50%; border: 0; flex: none;
        display: inline-grid; place-items: center; cursor: pointer;
        background: transparent; color: var(--flow-ui-text); transition: var(--flow-ui-transition);
    }
    .icon-btn:hover:not(:disabled) { background: var(--flow-ui-surface-hover); }
    .icon-btn:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }
    .icon-btn:disabled { opacity: var(--opacity-disabled); cursor: default; }
    .icon-btn .fu-glyph { filter: var(--flow-ui-glyph-filter); }
    .icon-btn.send { background: var(--flow-ui-accent); color: var(--flow-ui-on-accent); }
    .composer .send[data-complete] {
        width: auto; height: auto; min-height: var(--flow-ui-tap); min-width: 0; flex-shrink: 1;
        border-radius: var(--flow-ui-radius-full); padding: 6px 14px;
        font: inherit; font-size: var(--flow-ui-font-size-sm); font-weight: 600;
    }
    .icon-btn.send:disabled { background: var(--flow-ui-surface-hover); color: var(--flow-ui-text); }
    .icon-btn.send:disabled .fu-glyph { filter: var(--flow-ui-glyph-filter); }
    .icon-btn.send:not(:disabled):hover { background: var(--flow-ui-accent-hover); }
    .icon-btn.send .fu-glyph { filter: var(--flow-ui-glyph-on-accent-filter); }
    flow-ui-task-controls::part(control) {
        width: 34px; height: 34px; border: 0; box-shadow: none;
        background: var(--flow-ui-text); color: var(--flow-ui-page-background);
    }
    flow-ui-task-controls::part(control):focus-visible { box-shadow: var(--flow-ui-focus-ring); }
    .icon-btn[aria-pressed='true'] { background: var(--flow-ui-accent-muted); color: var(--flow-ui-accent); }
    @media (prefers-reduced-motion: reduce) {
        .composer, .icon-btn, .msg-action, .bubble-observability-actions { transition: none; }
    }
`;
