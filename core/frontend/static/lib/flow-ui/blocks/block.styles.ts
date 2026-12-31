/**
 * Библиотека стилей блоков Flow UI — один визуальный язык для страницы, ленты и холста редактора.
 * Только ``--flow-ui-*`` токены (``shell/tokens.css``); переходы — по конкретным свойствам.
 * ``.fu-prose`` — общая типографика Markdown: блок ``markdown`` и ответ агента в ленте.
 */

import { css } from 'lit';
import { priceActionStyles } from '../../styles/shared/price-action.styles.js';
import { contextProgressStyles } from '../../components/llm/context-progress.js';
import { disclosureStyles } from '../../styles/shared/disclosure.styles.js';
import { timeChoiceStyles } from '../../utils/time-choice.js';

export const fileStyles = css`
    .fu-file {
        scroll-margin-block: var(--flow-ui-space-3);
        display: flex; align-items: center; gap: var(--flow-ui-space-3); padding: var(--flow-ui-space-3);
        min-width: 0; min-height: var(--flow-ui-tap); box-sizing: border-box;
        border: 1px solid var(--flow-ui-border); border-radius: var(--flow-ui-radius-lg);
        background: var(--flow-ui-card); color: var(--flow-ui-text); text-decoration: none; text-align: start;
        font: inherit; font-size: var(--flow-ui-font-size-sm); transition: var(--flow-ui-transition);
    }
    :is(a,button).fu-file { cursor: pointer; }
    :is(a,button).fu-file:hover { background: var(--flow-ui-surface-hover); border-color: var(--flow-ui-accent); }
    .fu-file[aria-current] { background: color-mix(in srgb, var(--flow-ui-accent) 7%, var(--flow-ui-page-background)); border-color: color-mix(in srgb, var(--flow-ui-accent) 68%, var(--flow-ui-border)); }
    .fu-file:focus-visible { outline: var(--flow-ui-focus-outline); }
    .fu-file .thumb { display: grid; place-items: center; flex: none; width: 40px; height: 44px; background: var(--flow-ui-accent-muted); border-radius: var(--flow-ui-radius-md); }
    .fu-file .file-meta { flex: 1; min-width: 0; display: grid; gap: var(--flow-ui-space-1); }
    .fu-file .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; }
    .fu-file .meta { font-size: var(--flow-ui-font-size-xs); color: var(--flow-ui-text-secondary); font-variant-numeric: tabular-nums; }
    .fu-file > .fu-glyph { flex: none; filter: var(--flow-ui-glyph-filter); }
    @media (prefers-reduced-motion: reduce) { .fu-file { transition: none; } }
`;

export const blockStyles = css`
    ${priceActionStyles}
    .price-action { color: var(--flow-ui-accent); background: var(--flow-ui-accent-muted); }
    ${fileStyles}
    ${disclosureStyles}
    ${contextProgressStyles}
    .fu-block {
        min-width: 0;
        box-sizing: border-box;
        width: calc(var(--fu-span, 12) / 12 * 100%);
        justify-self: start;
        align-self: start;
    }
    /* Grid — justify-self; flex-колонка (страница с лентой, .fu-column) — align-self. */
    .fu-block[data-align='center'] { justify-self: center; align-self: center; }
    .fu-block[data-align='end'] { justify-self: end; align-self: end; }
    .fu-block[data-block-type='button'],
    .fu-block[data-block-type='link'],
    .fu-block[data-block-type='badge'],
    .fu-block[data-block-type='status'] {
        width: max(min-content, calc(var(--fu-span, 12) / 12 * 100%));
        min-width: min-content;
    }
    .fu-block[data-span='12'],
    .fu-block[data-block-type='conversation'] {
        width: 100%;
        justify-self: stretch;
    }
    .fu-block[data-block-type='conversation'] { align-self: stretch; }
    .fu-block[data-selected='true'] { outline: var(--flow-ui-focus-outline); border-radius: var(--flow-ui-radius-sm); }
    :host([editing]) .fu-block { cursor: pointer; }
    :host([editing]) .fu-button,
    :host([editing]) .fu-link,
    :host([editing]) .fu-prompts button { pointer-events: none; }
    /* iframe sandbox ест клики — без этого html-блок на холсте нельзя выделить. */
    :host([editing]) flow-ui-html-block { pointer-events: none; }
    img.fu-glyph { display: block; filter: var(--flow-ui-glyph-filter); }
    svg.fu-glyph { display: block; flex: none; fill: none; stroke: currentColor; }

    /* Раскладка */
    .fu-section > h3 { margin: 0 0 2px; font-size: var(--flow-ui-font-size-xs); font-weight: 650; letter-spacing: .06em; text-transform: uppercase; color: var(--flow-ui-muted); }
    .fu-columns { display: grid; gap: var(--flow-ui-space-4); grid-template-columns: var(--fu-columns, 1fr); }
    @media (max-width: 640px) { .fu-columns { grid-template-columns: 1fr; } }
    .fu-column {
        display: flex; flex-direction: column; gap: var(--flow-ui-space-3);
        min-width: 0; min-height: 100%; align-items: start;
    }
    .fu-column > .fu-block[data-align='center'] { align-self: center; }
    .fu-column > .fu-block[data-align='end'] { align-self: end; }
    .fu-column > .fu-block[data-span='12'] { align-self: stretch; }
    .fu-column > .fu-block[data-valign='center'] { margin-block: auto; }
    .fu-column > .fu-block[data-valign='end'] { margin-top: auto; }
    :host([editing]) .fu-columns {
        padding: 6px; border: 1px dashed color-mix(in srgb, var(--flow-ui-accent) 32%, var(--flow-ui-border));
        border-radius: var(--flow-ui-radius-lg); background: color-mix(in srgb, var(--flow-ui-surface) 45%, transparent);
    }
    :host([editing]) .fu-column {
        min-height: 88px; padding: 8px; border: 1px dashed var(--flow-ui-border);
        border-radius: var(--flow-ui-radius-md); background: var(--flow-ui-page-background, var(--flow-ui-card));
    }
    :host([editing]) .fu-section, :host([editing]) .fu-tab-panel {
        min-height: 72px; padding: 8px; border: 1px dashed var(--flow-ui-border);
        border-radius: var(--flow-ui-radius-md);
    }
    .fu-container-empty {
        display: grid; place-items: center; min-height: 64px; padding: 16px 10px;
        color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-xs); text-align: center; pointer-events: none;
    }
    .fu-tabs > nav { display: inline-flex; gap: 2px; padding: 3px; border-radius: var(--flow-ui-radius-full); background: var(--flow-ui-surface); justify-self: start; max-width: 100%; overflow: auto; scrollbar-width: none; }
    .fu-tabs > nav button { border: 0; border-radius: var(--flow-ui-radius-full); padding: 6px 14px; background: transparent; color: var(--flow-ui-muted); font: inherit; font-size: var(--flow-ui-font-size-sm); font-weight: 550; white-space: nowrap; cursor: pointer; transition: var(--flow-ui-transition); }
    .fu-tabs > nav button:hover { color: var(--flow-ui-text); }
    .fu-tabs > nav button[aria-selected='true'] { color: var(--flow-ui-text); background: var(--flow-ui-panel-strong); box-shadow: 0 1px 2px rgba(0, 0, 0, .12); }

    /* Типографика */
    .fu-heading { margin: 0; color: var(--flow-ui-heading); line-height: var(--flow-ui-line-height-tight); letter-spacing: -.015em; overflow-wrap: anywhere; }
    h1.fu-heading { font-size: 28px; font-weight: 700; } h2.fu-heading { font-size: 22px; font-weight: 650; } h3.fu-heading { font-size: 17px; font-weight: 650; }
    .fu-markdown, .fu-prose { color: var(--flow-ui-text); font-size: var(--flow-ui-font-size-body); line-height: var(--flow-ui-line-height); overflow-wrap: anywhere; }
    .fu-prose > :first-child, .fu-markdown > :first-child { margin-top: 0; } .fu-prose > :last-child, .fu-markdown > :last-child { margin-bottom: 0; }
    .fu-prose p, .fu-markdown p { margin: 0 0 .85em; }
    .fu-prose h1, .fu-prose h2, .fu-prose h3, .fu-prose h4, .fu-markdown h1, .fu-markdown h2, .fu-markdown h3, .fu-markdown h4 { margin: 1.3em 0 .5em; color: var(--flow-ui-heading); line-height: var(--flow-ui-line-height-tight); letter-spacing: -.01em; font-weight: 650; }
    .fu-prose h1, .fu-markdown h1 { font-size: 1.5em; } .fu-prose h2, .fu-markdown h2 { font-size: 1.3em; } .fu-prose h3, .fu-markdown h3 { font-size: 1.12em; } .fu-prose h4, .fu-markdown h4 { font-size: 1em; }
    .fu-prose ul, .fu-prose ol, .fu-markdown ul, .fu-markdown ol { margin: .3em 0 .9em; padding-left: 1.45em; }
    .fu-prose li, .fu-markdown li { margin: .28em 0; } .fu-prose li > p, .fu-markdown li > p { margin: 0; }
    .fu-prose strong, .fu-markdown strong { font-weight: 650; }
    .fu-prose a, .fu-markdown a { color: var(--flow-ui-accent); text-decoration: underline; text-decoration-color: color-mix(in srgb, var(--flow-ui-accent) 40%, transparent); text-underline-offset: 3px; }
    .fu-prose code, .fu-markdown code { font-family: var(--font-mono); font-size: .9em; padding: .12em .4em; border-radius: var(--flow-ui-radius-inset); background: var(--flow-ui-code-bg); }
    .fu-prose pre, .fu-markdown pre { margin: .6em 0 1em; padding: 12px 14px; border-radius: var(--flow-ui-radius-md); background: var(--flow-ui-code-bg); overflow: auto; line-height: 1.55; }
    .fu-prose pre code, .fu-markdown pre code { padding: 0; border-radius: 0; background: transparent; font-size: var(--flow-ui-font-size-mono); }
    .fu-prose blockquote, .fu-markdown blockquote { margin: .6em 0 1em; padding: 2px 0 2px 14px; border-left: 3px solid color-mix(in srgb, var(--flow-ui-accent) 55%, transparent); color: var(--flow-ui-text-secondary); }
    .fu-prose hr, .fu-markdown hr { border: 0; border-top: 1px solid var(--flow-ui-border); margin: 1.2em 0; }
    .fu-prose img, .fu-markdown img { max-width: 100%; border-radius: var(--flow-ui-radius-md); }
    .fu-prose table, .fu-markdown table { width: 100%; margin: .6em 0 1em; border-collapse: collapse; font-size: .93em; display: block; overflow: auto; }
    .fu-prose th, .fu-prose td, .fu-markdown th, .fu-markdown td { padding: 8px 12px; text-align: left; border-bottom: 1px solid var(--flow-ui-border); vertical-align: top; }
    .fu-prose th, .fu-markdown th { font-weight: 600; color: var(--flow-ui-text-secondary); }
    .fu-media { display: block; max-width: 100%; border-radius: var(--flow-ui-radius-lg); }
    video.fu-media, audio.fu-media { width: 100%; height: auto; }
    .fu-code { margin: 0; padding: 12px 14px; border-radius: var(--flow-ui-radius-md); background: var(--flow-ui-code-bg); color: var(--flow-ui-text); font: var(--flow-ui-font-size-mono)/1.55 var(--font-mono); overflow: auto; white-space: pre; }
    .fu-badge, .fu-status { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: var(--flow-ui-radius-full); font-size: var(--flow-ui-font-size-xs); font-weight: 600; line-height: 1.4; background: color-mix(in srgb, currentColor 12%, transparent); color: var(--flow-ui-text); }
    .fu-status::before { content: ''; width: 7px; height: 7px; border-radius: 50%; background: currentColor; flex: none; }
    [data-tone='info'] { color: var(--flow-ui-info); } [data-tone='success'] { color: var(--flow-ui-success); }
    [data-tone='warning'] { color: var(--flow-ui-warning); } [data-tone='danger'] { color: var(--flow-ui-danger); }
    .fu-alert { display: grid; gap: 4px; padding: 12px 16px; border-radius: var(--flow-ui-radius-lg); border: 1px solid color-mix(in srgb, currentColor 28%, transparent); background: color-mix(in srgb, currentColor 8%, transparent); font-size: var(--flow-ui-font-size-sm); line-height: 1.5; }
    .fu-alert[data-tone='neutral'] { color: var(--flow-ui-text); border-color: var(--flow-ui-border); background: var(--flow-ui-card); }
    .fu-alert strong { font-weight: 650; } .fu-alert p { margin: 0; color: var(--flow-ui-text); }
    .fu-metric { display: grid; gap: 2px; padding: 14px 16px; border-radius: var(--flow-ui-radius-lg); background: var(--flow-ui-card); border: 1px solid var(--flow-ui-border); }
    .fu-metric .label, .fu-metric .hint { font-size: var(--flow-ui-font-size-xs); color: var(--flow-ui-muted); }
    .fu-metric .value { font-size: 26px; font-weight: 700; letter-spacing: -.02em; line-height: 1.2; color: var(--flow-ui-heading); font-variant-numeric: tabular-nums; }
    .fu-progress { display: grid; gap: 6px; font-size: var(--flow-ui-font-size-xs); color: var(--flow-ui-muted); }
    .fu-progress progress { width: 100%; height: 6px; accent-color: var(--flow-ui-accent); }
    .fu-empty { display: grid; gap: 4px; padding: 28px 16px; text-align: center; border: 1px dashed var(--flow-ui-border); border-radius: var(--flow-ui-radius-lg); color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-sm); }
    .fu-empty strong { color: var(--flow-ui-text); font-size: var(--flow-ui-font-size-body); }
    .fu-divider { border: 0; border-top: 1px solid var(--flow-ui-border); margin: 4px 0; }

    ${timeChoiceStyles}
    .fu-field {
        --time-accent: var(--flow-ui-accent); --time-secondary: var(--flow-ui-text-secondary);
        display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px;
    }
    .fu-select { position: relative; }
    .fu-field .fu-select select:not([multiple]) {
        appearance: none; height: var(--flow-ui-control-height); padding-inline-end: 38px; text-overflow: ellipsis;
    }
    .fu-select > .fu-glyph {
        position: absolute; inset-inline-end: 12px; top: 50%; transform: translateY(-50%); pointer-events: none;
    }
    @media (forced-colors: active) {
        .fu-field .fu-select select:not([multiple]) { appearance: auto; padding-inline-end: 0; }
        .fu-select > .fu-glyph { display: none; }
    }
    .fu-field > label, .fu-field > .label { font-size: var(--flow-ui-font-size-sm); font-weight: 550; color: var(--flow-ui-text-secondary); }
    .fu-field .req { color: var(--flow-ui-danger); margin-left: 2px; }
    .fu-field input:not([type='checkbox']):not([type='range']):not([type='radio']), .fu-field textarea, .fu-field select {
        width: 100%; min-width: 0; min-height: var(--flow-ui-control-height); box-sizing: border-box; padding: 9px 12px; border-radius: var(--flow-ui-control-radius); border: 1px solid var(--flow-ui-control-border);
        background: var(--flow-ui-input); color: var(--flow-ui-text); font: inherit; font-size: var(--flow-ui-font-size-body); line-height: 1.4; outline: none; transition: var(--flow-ui-transition);
    }
    .fu-field input::placeholder, .fu-field textarea::placeholder { color: var(--flow-ui-muted); }
    .fu-field input:hover, .fu-field textarea:hover, .fu-field select:hover { border-color: color-mix(in srgb, var(--flow-ui-text) 22%, var(--flow-ui-border)); }
    .fu-field input:focus-visible, .fu-field textarea:focus-visible, .fu-field select:focus-visible { border-color: var(--flow-ui-focus-border); box-shadow: var(--flow-ui-field-ring); }
    .fu-field[data-invalid='true'] input, .fu-field[data-invalid='true'] textarea, .fu-field[data-invalid='true'] select { border-color: color-mix(in srgb, var(--flow-ui-danger) 65%, transparent); }
    .fu-field textarea { min-height: 96px; resize: vertical; }
    .fu-field output { min-width: 3ch; text-align: right; font-variant-numeric: tabular-nums; color: var(--flow-ui-text-secondary); font-size: var(--flow-ui-font-size-sm); }
    .fu-field .error { font-size: var(--flow-ui-font-size-xs); color: var(--flow-ui-danger); }
    .fu-toggle { display: flex; align-items: center; gap: 10px; cursor: pointer; color: var(--flow-ui-text); font-size: var(--flow-ui-font-size-body); }
    .fu-toggle input { accent-color: var(--flow-ui-accent); width: 18px; height: 18px; margin: 0; }
    .fu-switch-track { position: relative; width: 40px; height: 22px; border-radius: var(--flow-ui-radius-full); background: color-mix(in srgb, var(--flow-ui-text) 22%, transparent); transition: background-color 160ms cubic-bezier(0.4, 0, 0.2, 1); flex: none; }
    .fu-switch-track::after { content: ''; position: absolute; top: 3px; left: 3px; width: 16px; height: 16px; border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0, 0, 0, .25); transition: transform 160ms cubic-bezier(0.4, 0, 0.2, 1); }
    .fu-toggle input:checked + .fu-switch-track { background: var(--flow-ui-accent); }
    .fu-toggle input:checked + .fu-switch-track::after { transform: translateX(18px); }
    .fu-toggle input:focus-visible + .fu-switch-track { box-shadow: var(--flow-ui-focus-ring); }
    .fu-toggle input.visually-hidden { position: absolute; opacity: 0; width: 0; height: 0; }
    .fu-slider-row, .fu-control-row { display: flex; gap: 10px; align-items: center; min-width: 0; }
    .fu-slider-row input[type='range'] { flex: 1 1 auto; min-width: 0; accent-color: var(--flow-ui-accent); }
    .fu-control-row > input { flex: 1 1 auto; min-width: 0; }
    .fu-upload { display: grid; gap: 8px; padding: 20px 16px; border: 1px dashed color-mix(in srgb, var(--flow-ui-text) 22%, transparent); border-radius: var(--flow-ui-radius-lg); background: var(--flow-ui-card); text-align: center; color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-sm); cursor: pointer; transition: var(--flow-ui-transition); }
    .fu-upload:hover { border-color: color-mix(in srgb, var(--flow-ui-accent) 60%, transparent); color: var(--flow-ui-text); }
    .fu-upload ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; text-align: left; font-size: var(--flow-ui-font-size-xs); color: var(--flow-ui-text); }

    /* Кнопки и ссылки */
    .fu-button, .fu-link { max-width: 100%; box-sizing: border-box; overflow-wrap: anywhere; cursor: pointer; font: inherit; }
    .fu-button {
        display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: var(--flow-ui-control-height);
        padding: 8px 16px; border-radius: var(--flow-ui-control-radius); border: 1px solid transparent;
        font-size: 14px; font-weight: 600; line-height: 1.4; text-decoration: none; transition: var(--flow-ui-transition);
    }
    .fu-section > .fu-block > .fu-button[data-variant='secondary'] {
        width: 100%; justify-content: space-between; text-align: start; font-weight: 500; padding-block: 12px;
        &::after { content: ''; flex: none; width: 6px; height: 6px; border: solid var(--flow-ui-muted); border-width: 1.5px 1.5px 0 0; transform: rotate(45deg); }
        &:dir(rtl)::after { transform: rotate(-135deg); }
        &:not(:disabled):hover { border-color: var(--flow-ui-focus-border); }
    }
    .fu-button:disabled { opacity: .5; cursor: default; }
    .fu-button:not(:disabled):active { transform: translateY(1px); }
    .fu-button[data-variant='primary'] { background: var(--flow-ui-primary); color: var(--flow-ui-primary-text); }
    .fu-button[data-variant='primary']:not(:disabled):hover { background: var(--flow-ui-primary-hover); }
    .fu-button[data-variant='primary'] img.fu-glyph { filter: var(--flow-ui-glyph-on-accent-filter); }
    .fu-button[data-variant='secondary'] { background: var(--flow-ui-card); color: var(--flow-ui-text); border-color: var(--flow-ui-border); }
    .fu-button[data-variant='secondary']:not(:disabled):hover { background: var(--flow-ui-surface-hover); }
    .fu-button[data-variant='ghost'] { background: transparent; color: var(--flow-ui-text); }
    .fu-button[data-variant='ghost']:not(:disabled):hover { background: var(--flow-ui-surface-hover); }
    .fu-button[data-variant='danger'] { background: var(--flow-ui-danger-fill); color: var(--flow-ui-danger-text); }
    .fu-button[data-variant='danger']:not(:disabled):hover { background: var(--flow-ui-danger-hover); }
    .fu-link { border-radius: var(--flow-ui-radius-xs); display: inline-block; padding-block: 5px; color: var(--flow-ui-accent); background: none; border: 0; text-decoration: underline; text-decoration-color: color-mix(in srgb, var(--flow-ui-accent) 40%, transparent); text-underline-offset: 3px; }
    .fu-prose a:hover, .fu-markdown a:hover, .fu-link:hover { text-decoration-color: currentColor; }
    .fu-link:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }

    /* Данные */
    .fu-table-wrap { overflow: auto; border: 1px solid var(--flow-ui-border); border-radius: var(--flow-ui-radius-lg); background: var(--flow-ui-card); }
    .fu-table { width: 100%; border-collapse: collapse; font-size: var(--flow-ui-font-size-sm); }
    .fu-table th, .fu-table td { padding: 10px 14px; text-align: left; border-bottom: 1px solid var(--flow-ui-border); white-space: nowrap; }
    .fu-table tbody tr:last-child td { border-bottom: 0; }
    .fu-table th { font-size: var(--flow-ui-font-size-xs); font-weight: 650; letter-spacing: .03em; text-transform: uppercase; color: var(--flow-ui-muted); background: var(--flow-ui-surface-subtle); position: sticky; top: 0; }
    .fu-table tbody tr[data-clickable] { cursor: pointer; transition: background-color 120ms cubic-bezier(0.4, 0, 0.2, 1); } .fu-table tbody tr[data-clickable]:hover { background: var(--flow-ui-surface-hover); }
    .fu-chart { container-type: inline-size; margin: 0; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr); overflow-wrap: anywhere; gap: 10px; padding: 14px 16px; border: 1px solid var(--flow-ui-border); border-radius: var(--flow-ui-radius-lg); background: var(--flow-ui-card); }
    .fu-chart .title { font-size: var(--flow-ui-font-size-sm); font-weight: 600; color: var(--flow-ui-text); }
    .fu-chart [role="img"] svg { width: 100%; height: auto; display: block; color: var(--flow-ui-text-secondary); font-variant-numeric: tabular-nums; }
    .fu-chart[data-kind="pie"] [role="img"] svg { max-width: 14rem; margin: auto; }
    .fu-chart summary { cursor: pointer; color: var(--flow-ui-accent); font-size: var(--flow-ui-font-size-sm); padding-block: 6px; }
    .fu-chart summary:focus-visible { outline: var(--flow-ui-focus-outline); }
    .fu-chart .fu-table-wrap { max-height: 22rem; font-variant-numeric: tabular-nums; }
    .fu-chart th { white-space: normal; overflow-wrap: normal; letter-spacing: normal; text-transform: none; }
    .fu-chart :is(th,td) { padding: 7px 8px; }
    @container (max-width: 340px) {
        .fu-chart :is(th,td) { padding: 6px; }
        .fu-chart svg text { font-size: 13px; }
    }
    .fu-chart :is(th,td):not(:first-child) { text-align: end; }
    .fu-chart .legend { display: flex; flex-wrap: wrap; gap: 10px; font-size: var(--flow-ui-font-size-xs); color: var(--flow-ui-muted); }
    .fu-chart .legend svg { margin-inline-end: 6px; vertical-align: middle; }
    .fu-json { margin: 0; padding: 12px 14px; border-radius: var(--flow-ui-radius-md); background: var(--flow-ui-code-bg); color: var(--flow-ui-text); font: var(--flow-ui-font-size-xs)/1.55 var(--font-mono); overflow: auto; max-height: 360px; }
    .fu-card { display: grid; gap: 6px; padding: 14px 16px; border-radius: var(--flow-ui-radius-lg); border: 1px solid var(--flow-ui-border); background: var(--flow-ui-card); }
    .fu-card .head { display: flex; align-items: center; justify-content: space-between; gap: 10px; font-weight: 600; color: var(--flow-ui-text); }
    .fu-card .head > span:first-child { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
    .fu-card .sub, .fu-card p { margin: 0; font-size: var(--flow-ui-font-size-sm); line-height: 1.5; color: var(--flow-ui-text-secondary); overflow-wrap: anywhere; }
    .fu-card dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 14px; margin: 4px 0 0; font-size: var(--flow-ui-font-size-xs); }
    .fu-card:is([data-card="action_preview"],[data-card="action_result"]) {
        grid-template-columns: minmax(0, 1fr); gap: var(--flow-ui-space-3);
        .head { flex-wrap: wrap; overflow-wrap: anywhere; }
        .head > span:first-child { flex: 1 1 12rem; }
    }
    .fu-card[data-card="action_preview"] dl { font-size: var(--flow-ui-font-size-sm); grid-template-columns: fit-content(35%) minmax(0, 1fr); overflow-wrap: anywhere; }
    .fu-card[data-card="action_preview"] summary { cursor: pointer; color: var(--flow-ui-accent); padding-block: var(--flow-ui-space-2); }
    .fu-card[data-card="action_preview"] pre { max-height: 18rem; overflow: auto; }
    .fu-card dt { color: var(--flow-ui-muted); } .fu-card dd { margin: 0; color: var(--flow-ui-text); overflow-wrap: anywhere; }
    .fu-file-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--flow-ui-space-2); }

    /* Платформенные */
    .fu-identity { display: flex; align-items: center; gap: 12px; min-width: 0; }
    .fu-identity img {
        width: 40px; height: 40px; border-radius: 50%; object-fit: contain; flex: none;
        padding: 7px; box-sizing: border-box;
        background: var(--flow-ui-logo-disc-bg); border: 1px solid var(--flow-ui-logo-disc-border); box-shadow: var(--flow-ui-logo-disc-shadow);
    }
    .fu-avatar img { width: 40px; height: 40px; border-radius: 50%; object-fit: cover; flex: none; background: var(--flow-ui-logo-disc-bg); }
    .fu-identity .title { font-weight: 650; font-size: var(--flow-ui-font-size-body); letter-spacing: -.01em; color: var(--flow-ui-heading); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .fu-avatar { display: inline-flex; align-items: center; gap: 10px; color: var(--flow-ui-text); }
    .fu-avatar .initials { width: 40px; height: 40px; border-radius: 50%; display: inline-grid; place-items: center; background: var(--flow-ui-accent-muted); color: var(--flow-ui-accent); font-weight: 700; font-size: var(--flow-ui-font-size-sm); }
    .fu-section, .fu-tabs, .fu-tab-panel, .fu-slot { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--flow-ui-space-3); }
    .fu-slot > .title { font-size: var(--flow-ui-font-size-xs); font-weight: 650; color: var(--flow-ui-muted); text-transform: uppercase; letter-spacing: .06em; }
    .fu-slot-empty { padding: 18px; border: 1px dashed var(--flow-ui-border); border-radius: var(--flow-ui-radius-lg); color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-sm); text-align: center; }
    .fu-activity, .fu-chips, .typing {
        min-width: 0; max-width: 100%; box-sizing: border-box; font-size: var(--flow-ui-font-size-sm);
        color: var(--flow-ui-text-secondary); line-height: 1.5; overflow-wrap: anywhere;
    }
    .fu-activity, .fu-chips { width: fit-content; }
    .fu-activity[open] { width: 100%; }
    .fu-activity > summary, .fu-chip:not(details), details.fu-chip summary, .typing {
        display: flex; align-items: center; gap: var(--flow-ui-space-2); min-height: 34px;
    }
    .fu-activity summary, details.fu-chip summary { border-radius: var(--flow-ui-radius-sm); }
    .fu-activity summary:focus-visible, details.fu-chip summary:focus-visible { outline: var(--flow-ui-focus-outline); }
    .step-marks { display: flex; padding-inline-start: 5px; color: var(--flow-ui-accent); }
    .step-marks span {
        display: grid; place-items: center; width: 22px; height: 22px; margin-inline-start: -5px;
        border-radius: 50%; background: var(--flow-ui-panel-strong); border: 1px solid var(--flow-ui-border);
    }
    .fu-chip svg { flex: none; color: var(--flow-ui-accent); }
    .step-count {
        font-size: var(--flow-ui-font-size-xs); font-variant-numeric: tabular-nums; padding: 1px 7px;
        border-radius: var(--flow-ui-radius-full); background: var(--flow-ui-accent-muted); color: var(--flow-ui-accent);
    }
    .fu-activity[open] > .fu-chips {
        width: auto; border-inline-start: 1px solid var(--flow-ui-border); margin-inline-start: 9px;
        padding-inline-start: var(--flow-ui-space-4);
    }
    .fu-chip { min-width: 0; max-width: 100%; box-sizing: border-box; }
    .fu-chip[data-status='running'], .typing, .fu-chip .brain-icon, .devicon { color: var(--flow-ui-accent); }
    .fu-chip[data-status='error'], .fu-activity[data-error] > summary { color: var(--flow-ui-danger); }
    .fu-chip .detail { color: var(--flow-ui-muted); }
    .fu-chip:is(span):not(:has(svg, .wave))::before {
        content: ''; flex: none; width: 6px; height: 6px; border-radius: 50%; background: currentColor;
    }
    .fu-chip pre { white-space: pre-wrap; }
    .fu-chip pre, .memory-detail {
        font: inherit; margin: 0; padding: var(--flow-ui-space-3);
        background: var(--flow-ui-card); border-radius: var(--flow-ui-radius-md);
    }
    .typing { font-weight: 550; }
    .wave { display: inline-flex; flex: none; align-items: center; gap: 2px; height: 18px; }
    .wave i { width: 3px; height: 12px; border-radius: var(--flow-ui-radius-2xs); background: currentColor; animation: fu-wave var(--flow-ui-pulse) ease-in-out infinite; }
    .wave i:nth-child(even) { height: 16px; }
    .wave i:nth-child(2) { animation-delay: calc(var(--flow-ui-pulse) * -.85); }
    .wave i:nth-child(3) { animation-delay: calc(var(--flow-ui-pulse) * -.7); }
    .phase { animation: fu-reveal var(--flow-ui-enter); }
    @keyframes fu-wave { 0%, 100% { transform: scaleY(.35); opacity: .55; } 45% { transform: scaleY(1); opacity: 1; } }
    @keyframes fu-reveal { from { transform: translateY(-4px); opacity: 0; } }
    @media (max-width: 520px), (pointer: coarse) {
        .fu-activity summary, details.fu-chip summary { min-height: var(--flow-ui-tap); }
    }
    .memory-entities { display: flex; flex-direction: column; gap: 6px; margin-bottom: 8px; }
    .memory-entity { display: flex; align-items: center; gap: 7px; }
    .memory-entity .entity-dot { width: 8px; height: 8px; border-radius: 50%; flex: none; background: #c084fc; box-shadow: 0 0 6px currentColor; }
    .memory-entity .entity-dot[data-type='fact'] { background: #38bdf8; }
    .memory-entity .entity-dot[data-type='note'] { background: #a78bfa; }
    .memory-entity .entity-dot[data-type='company'] { background: #fbbf24; }
    .memory-entity .entity-dot[data-type='person'] { background: #34d399; }
    .memory-entity .entity-name { font-weight: 600; color: var(--flow-ui-text); white-space: normal; flex: 1; min-width: 0; }
    .memory-entity a.entity-name { text-decoration: underline; text-underline-offset: 3px; overflow-wrap: anywhere; }
    .memory-entity .entity-score { flex: 0 1 64px; height: 4px; border-radius: var(--flow-ui-radius-full); background: color-mix(in srgb, #7c3aed 14%, transparent); overflow: hidden; min-width: 40px; }
    .memory-entity .score-bar { display: block; height: 100%; border-radius: var(--flow-ui-radius-full); background: linear-gradient(90deg, #a78bfa, #7c3aed); }
    .memory-entity .entity-type { color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-xs); flex: none; }
    .memory-meta { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: var(--flow-ui-font-size-xs); color: var(--flow-ui-text-secondary); }
    .memory-entities + .memory-meta { border-top: 1px solid var(--flow-ui-border); padding-top: 7px; }
    .fu-prompts { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; }
    .fu-prompts button { padding: 9px 16px; border-radius: var(--flow-ui-radius-full); border: 1px solid var(--flow-ui-border); background: var(--flow-ui-card); color: var(--flow-ui-text); font: inherit; font-size: var(--flow-ui-font-size-sm); line-height: 1.4; text-align: left; cursor: pointer; transition: var(--flow-ui-transition); }
    .fu-prompts button:hover:not(:disabled) { background: var(--flow-ui-surface-hover); border-color: color-mix(in srgb, var(--flow-ui-text) 20%, var(--flow-ui-border)); }
    .fu-tabs > nav button:focus-visible, .fu-button:focus-visible, .fu-prompts button:focus-visible { outline: none; box-shadow: var(--flow-ui-focus-ring); }
    .fu-prompts button:disabled { opacity: .55; cursor: default; }
    .fu-preview img { width: 100%; border-radius: var(--flow-ui-radius-md); border: 1px solid var(--flow-ui-border); }
    .fu-reflection { padding: 10px 14px; border-left: 3px solid var(--flow-ui-accent); background: var(--flow-ui-accent-muted); border-radius: 0 var(--flow-ui-radius-md) var(--flow-ui-radius-md) 0; color: var(--flow-ui-text); font-size: var(--flow-ui-font-size-sm); line-height: 1.5; }
    .fu-reflection[data-tone="success"] { border-left-color: var(--flow-ui-success); }
    .fu-reflection[data-tone="warning"] { border-left-color: var(--flow-ui-warning); }
    .fu-reflection[data-tone="error"] { border-left-color: var(--flow-ui-danger); }
    .fu-reflection .reflection-detail { margin-top: 6px; color: var(--flow-ui-muted); white-space: pre-wrap; }
    .fu-html { display: block; width: 100%; border: 0; border-radius: var(--flow-ui-radius-md); background: transparent; }
    .fu-html-error, .fu-block-error { margin-top: 6px; padding: 8px 12px; border-radius: var(--flow-ui-radius-sm); background: color-mix(in srgb, var(--flow-ui-danger) 12%, transparent); color: var(--flow-ui-danger); font-size: var(--flow-ui-font-size-xs); line-height: 1.5; white-space: pre-wrap; }
    .fu-block-error { margin-top: 0; font-family: var(--font-mono); }
    .fu-block-empty { padding: 12px 14px; border: 1px dashed var(--flow-ui-border); border-radius: var(--flow-ui-radius-md); color: var(--flow-ui-muted); font-size: var(--flow-ui-font-size-xs); text-align: center; }
    .fu-trace { display: grid; gap: 4px; font-size: var(--flow-ui-font-size-xs); }
    .fu-trace li { display: flex; gap: 8px; align-items: baseline; color: var(--flow-ui-text); }
    .fu-trace .kind { color: var(--flow-ui-muted); min-width: 92px; font-family: var(--font-mono); font-size: 11.5px; }
    .fu-trace ol { margin: 0; padding: 0; list-style: none; }
    @media (prefers-reduced-motion: reduce) {
        .phase, .wave i { animation: none; }
        .fu-tabs > nav button, .fu-field input, .fu-field textarea, .fu-field select, .fu-switch-track, .fu-switch-track::after, .fu-upload, .fu-button, .fu-prompts button { transition: none; }
    }
`;
