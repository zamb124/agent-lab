import { css } from 'lit';

export const publicSearchPageStyles = css`
    :host {
        --search-columns: minmax(0, 1fr) minmax(22rem, 34%);
        --search-gutter: clamp(var(--space-4), 4vw, var(--space-12));
        --search-gap: clamp(var(--space-6), 4vw, var(--space-16));
        --search-width: min(76rem, calc(100% - 2 * var(--search-gutter)));
    }

    /* На прокрутке остаётся только строка запроса. */
    landing-header { position: relative; }
    .page { min-height: calc(100svh - var(--marketing-header-height)); }
    .search-head {
        padding-block: var(--space-4);
        background: var(--marketing-page-bg);
    }
    .search-head.is-active {
        position: sticky;
        top: 0;
        z-index: 2;
        border-bottom: 1px solid var(--border-default);
    }
    .search-head:not(.is-active) {
        padding-top: clamp(var(--space-8), 10svh, 8rem);
        background:
            radial-gradient(ellipse at 40% 54%, color-mix(in srgb, var(--accent) 11%, transparent), transparent 52%),
            radial-gradient(ellipse at 62% 54%, color-mix(in srgb, var(--accent-secondary) 6%, transparent), transparent 50%);
    }
    .search-brand {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: var(--space-2);
        margin-bottom: var(--space-4);
        font-size: var(--text-lg);
        letter-spacing: var(--tracking-tight);
        color: var(--text-secondary);
        font-weight: 500;
    }
    .search-title {
        margin: 0 0 var(--space-8);
        font-size: clamp(var(--text-2xl), 6.8vw, var(--text-display-md));
        line-height: var(--leading-tight);
        text-wrap: balance;
        padding-inline: var(--space-3);
        font-weight: 500;
        letter-spacing: var(--tracking-tight);
        text-align: center;
    }
    .search-shell, .results-wrap {
        display: grid;
        grid-template-columns: var(--search-columns);
        column-gap: var(--search-gap);
        width: var(--search-width);
        margin-inline: auto;
    }
    .search-shell { align-items: center; }
    .search-shell:focus-within { outline: none; }
    .search-head:not(.is-active) .search-shell {
        max-width: 46rem;
        grid-template-columns: minmax(0, 1fr);
        justify-items: center;
        row-gap: var(--space-4);
    }
    .page[data-entry='landing'] .search-line {
        animation: platformMotionFadeIn var(--motion-duration-enter) var(--motion-ease-standard);
    }
    .search-line {
        display: grid;
        grid-template-columns: var(--control-height) minmax(0, 1fr) auto var(--control-height);
        align-items: center;
        box-sizing: border-box;
        width: 100%;
        padding: var(--space-1);
        border: 1px solid var(--glass-border-medium);
        border-radius: var(--radius-xl);
        background: var(--bg-surface);
        transition: var(--motion-transition-interactive);
    }
    .search-line:focus-within {
        border-color: var(--accent);
        box-shadow: 0 0 0 var(--space-1) color-mix(in srgb, var(--accent) 12%, transparent);
    }
    .search-icon { display: grid; place-items: center; color: var(--text-tertiary); }
    .search-line input[type='search'] {
        color: var(--text-primary);
        width: 100%;
        height: var(--control-height);
        font-size: var(--text-lg);
    }
    input::placeholder { color: var(--text-tertiary); }
    button {
        font: inherit;
        color: inherit;
        padding: 0;
        background: transparent;
        border: none;
        cursor: pointer;
        transition: var(--motion-transition-interactive);
    }
    button:disabled { cursor: default; opacity: 0.55; }
    :is(button, a, summary):focus-visible {
        outline: var(--focus-outline);
    }
    :is(button, a, summary) { scroll-margin-top: 10rem; }
    .send-button, .icon-tool, .file-remove {
        display: grid;
        place-items: center;
        width: var(--control-height);
        height: var(--control-height);
        border-radius: var(--radius-lg);
    }
    .send-button, .answer-error-action {
        background: var(--accent);
        color: var(--text-on-accent);
    }
    .send-button:hover, .answer-error-action:hover { background: var(--accent-hover); }
    .search-shell .tool-row, .search-shell .mode-group, .mode-chip {
        display: flex;
        align-items: center;
        gap: var(--space-1);
        min-width: 0;
    }
    .search-shell .tool-row { padding: 0; width: 100%; }
    .search-shell .mode-group {
        flex: 1;
        padding: var(--space-1);
        border-radius: var(--radius-lg);
        background: var(--glass-tint-medium);
    }
    .search-shell .mode-chip {
        flex: auto;
        justify-content: center;
        min-height: var(--control-height);
        border-radius: var(--radius-md);
        font-size: var(--text-sm);
        font-weight: 500;
        padding: var(--space-1);
        color: var(--text-secondary);
        line-height: var(--leading-tight);
    }
    .mode-chip:hover, .icon-tool:hover, .file-remove:hover { background: var(--glass-tint-strong); }
    .search-shell .mode-chip[aria-pressed='true'] {
        background: var(--accent-subtle);
        color: var(--accent);
    }
    .icon-tool, .file-remove { color: var(--text-secondary); }
    .search-shell .side-tools { margin-right: var(--space-1); }
    .file-list {
        display: flex;
        flex-wrap: wrap;
        gap: var(--space-2);
        max-height: 20svh;
        overflow: auto;
        grid-column: 1 / -1;
        margin-top: var(--space-2);
    }
    .file-chip, .file-label {
        display: flex;
        min-width: 0;
        align-items: center;
        gap: var(--space-2);
        font-size: var(--text-sm);
    }
    .file-chip {
        padding-left: var(--space-3);
        border-radius: var(--radius-md);
        background: var(--bg-surface);
    }
    .file-name { max-width: 16rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .file-size { color: var(--text-tertiary); flex: none; }
    .results-wrap {
        align-items: start;
        margin-block: var(--space-4) var(--space-16);
        row-gap: var(--space-5);
        overflow-wrap: anywhere;
    }
    .side-column {
        display: grid;
        grid-template-columns: minmax(0, 1fr);
        gap: var(--space-6);
        min-width: 0;
        grid-column: 2;
        grid-row: 2 / span 2;
        position: sticky;
        top: 7rem;
        max-height: calc(100svh - 8rem);
        overflow-y: auto;
    }
    .page:has(.file-list) .side-column { position: static; max-height: none; }
    .question { grid-column: 1 / -1; min-width: 0; }
    .question nav, .question nav button, .question-title,
    .answer-actions, .answer-actions button, .examples button {
        display: flex;
        align-items: center;
        gap: var(--space-2);
    }
    .question nav, .answer-actions, .examples {
        font-size: var(--text-ui);
        color: var(--text-secondary);
    }
    .question nav { position: relative; }
    .conversation { flex: 1; min-width: 0; }
    .conversation summary {
        display: flex;
        align-items: center;
        width: fit-content;
        gap: var(--space-2);
        min-height: var(--control-height);
        cursor: pointer;
        list-style: none;
    }
    .conversation summary::-webkit-details-marker { display: none; }
    .conversation summary:hover, .conversation[open] summary { color: var(--accent); }
    .conversation[open] summary platform-icon:last-child { transform: rotate(180deg); }
    .turn-count {
        display: grid;
        place-items: center;
        min-width: 1.5rem;
        min-height: 1.5rem;
        border-radius: var(--radius-full);
        background: var(--accent-subtle);
        color: var(--accent);
        font-size: var(--text-sm);
    }
    .conversation ol {
        margin: 0 0 var(--space-2);
        padding: 0;
        list-style: none;
        border-block: 1px solid var(--border-default);
    }
    .conversation li + li { border-top: 1px solid var(--border-default); }
    .conversation button {
        width: 100%;
        padding-block: var(--space-2);
    }
    .turn-question { overflow-wrap: anywhere; }
    .turn-mode {
        margin-left: auto;
        color: var(--text-secondary);
        font-size: var(--text-sm);
        white-space: nowrap;
    }
    .conversation + .start-over { position: absolute; right: 0; top: 0; }
    @media (min-width: 961px) {
        .question[data-root="true"] {
            display: flex;
            flex-direction: row-reverse;
            justify-content: space-between;
            gap: var(--space-5);
        }
    }
    .sources-panel { scroll-margin-top: 10rem; }
    .sources-panel:focus-visible { outline: 2px solid var(--accent); outline-offset: var(--space-1); }
    .copy-answer { margin-left: auto; justify-content: center; min-width: var(--control-height); }
    .question nav button, .examples button, .answer-actions button {
        min-height: var(--control-height);
        text-align: start;
        min-width: 0;
    }
    .question nav button platform-icon, .examples platform-icon { flex: none; }
    .question .start-over {
        margin-left: auto;
        color: var(--accent);
        white-space: nowrap;
    }
    .question-title h1 {
        margin: 0;
        font-size: clamp(var(--text-2xl), 3vw, var(--text-display-sm));
        font-weight: 500;
        line-height: var(--leading-tight);
        letter-spacing: var(--tracking-tight);
    }
    .resolved-query {
        margin: var(--space-2) 0 0;
        color: var(--text-secondary);
        font-size: var(--text-ui);
    }
    .question-title .icon-tool { flex: none; }
    .answer-actions {
        border-top: 1px solid var(--border-default);
        gap: var(--space-5);
        margin: var(--space-4) 0 calc(-1 * var(--space-3));
        flex-wrap: wrap;
        row-gap: 0;
    }
    .answer-actions button:first-child, .examples platform-icon { color: var(--accent); }
    .question nav button:hover, .answer-actions button:hover, .examples button:hover,
    .related summary:hover { color: var(--accent-hover); }
    .related summary {
        color: var(--text-tertiary);
        line-height: var(--control-height);
        font-size: var(--text-ui);
        cursor: pointer;
    }
    .examples {
        display: grid;
        gap: var(--space-2);
        width: min(34rem, var(--search-width));
        margin: var(--space-8) auto;
    }
    .examples button {
        width: 100%;
        gap: var(--space-3);
        padding: var(--space-3) var(--space-4);
        border-radius: var(--radius-lg);
        background: var(--glass-tint-subtle);
        border: 1px solid var(--border-subtle);
        font-size: var(--text-base);
        line-height: var(--leading-normal);
    }
    .examples button:hover { border-color: var(--glass-border-medium); background: var(--glass-tint-medium); }
    .examples button platform-icon:last-child { margin-left: auto; color: var(--text-tertiary); }
    .panel-label, .source-site-row, .source-ai-label, .source-head {
        display: flex;
        align-items: center;
        gap: var(--space-2);
        margin: 0;
    }
    .panel-label {
        font-size: var(--text-lg);
        font-weight: 600;
        letter-spacing: var(--tracking-tight);
        line-height: var(--leading-tight);
        margin-bottom: var(--space-4);
    }
    .panel-label platform-icon, .source-ai-label { color: var(--accent); }
    .answer-panel, .source-ai-panel {
        padding: var(--space-6);
        border-radius: var(--radius-xl);
        border: 1px solid color-mix(in srgb, var(--accent) 24%, var(--border-subtle));
        background:
            radial-gradient(ellipse at top left, color-mix(in srgb, var(--accent) 14%, transparent), transparent 68%),
            radial-gradient(ellipse at top right, color-mix(in srgb, var(--accent-secondary) 7%, transparent), transparent 48%),
            var(--bg-surface);
    }
    .answer-panel[data-state='error'] {
        background: var(--bg-surface);
        border-color: color-mix(in srgb, var(--error) 36%, transparent);
    }
    .answer-mark {
        flex: none;
        display: grid;
        place-items: center;
        width: var(--space-8);
        height: var(--space-8);
        border-radius: var(--radius-md);
        background: var(--accent-gradient);
    }
    .answer-mark platform-icon { color: var(--bg-primary); }
    .answer-collapse { --overview-lines: 12; }
    .answer-collapse.is-collapsed {
        max-height: calc(var(--overview-lines) * 1.65em);
        overflow: hidden;
        mask-image: linear-gradient(to bottom, currentColor 80%, transparent);
    }
    .answer-toggle, .load-more {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: var(--space-2);
        font-size: var(--text-ui);
        font-weight: 500;
        color: var(--accent);
        min-height: var(--control-height);
    }
    .answer-toggle { margin: var(--space-2) auto 0; }
    .answer-toggle:hover, .load-more:hover { color: var(--accent-hover); }
    .citation-ending { white-space: nowrap; }
    .answer-citation {
        display: inline-grid;
        place-items: center;
        min-width: var(--space-6);
        min-height: var(--space-6);
        border-radius: var(--radius-full);
        background: color-mix(in srgb, var(--accent) 16%, transparent);
        margin-inline: 1px;
        font-size: var(--text-xs);
        vertical-align: text-top;
    }
    .answer-text .answer-citation:is(:focus-visible, :hover) {
        background: var(--accent-subtle);
        box-shadow: inset 0 0 0 1px var(--accent);
        text-decoration: none;
    }
    .citation-preview {
        display: grid;
        gap: var(--space-2);
        line-height: var(--leading-normal);
        font-size: var(--text-ui);
        overflow-wrap: anywhere;
    }
    .citation-preview span {
        display: flex;
        align-items: center;
        gap: var(--space-2);
        color: var(--accent);
        font-size: var(--text-sm);
    }
    .citation-preview .source-snippet {
        font-size: inherit;
        margin: 0;
        -webkit-line-clamp: 4;
    }
    .sources-panel h2 { font: inherit; margin: 0; }
    .sources-panel .citation-filter {
        display: inline-flex;
        align-items: center;
        gap: var(--space-1);
        padding-inline: var(--space-3);
        border-radius: var(--radius-full);
        min-height: var(--control-height);
        color: var(--text-secondary);
        background: var(--glass-tint-medium);
        font-weight: 500;
        font-size: var(--text-sm);
        margin-left: var(--space-1);
    }
    .citation-filter:hover, .citation-filter[aria-pressed="true"] {
        color: var(--accent);
        background: var(--accent-subtle);
    }
    .answer-text, .source-ai-markdown {
        font-size: var(--text-base);
        line-height: 1.65;
        overflow-wrap: anywhere;
    }
    .answer-text pre, .source-ai-markdown pre { white-space: pre-wrap; }
    .answer-error-action {
        min-height: var(--control-height);
        border-radius: var(--radius-md);
        padding-inline: var(--space-4);
        width: fit-content;
    }
    .answer-placeholder { font-size: var(--text-base); color: var(--text-secondary); }
    .stream-dot {
        display: inline-block;
        width: var(--space-2);
        height: var(--space-2);
        border-radius: var(--radius-full);
        background: var(--accent);
        animation: platformSkeletonPulse var(--motion-duration-loading) infinite;
    }
    .sources-panel .panel-label {
        flex-wrap: wrap;
        margin: 0;
        padding-bottom: var(--space-4);
        border-bottom: 1px solid var(--border-default);
    }
    .panel-count, .provider-panel {
        color: var(--text-tertiary);
        font-weight: 400;
        font-size: var(--text-sm);
        letter-spacing: var(--tracking-normal);
        font-variant-numeric: tabular-nums;
    }
    .panel-count { margin-left: auto; }
    .source-card {
        transition: var(--motion-transition-interactive);
        padding-block: var(--space-5);
        border-bottom: 1px solid var(--border-default);
    }
    .source-card:is(:focus-within, .is-cited) {
        background: color-mix(in srgb, var(--accent) 8%, transparent);
    }
    .source-site-row {
        font-size: var(--text-sm);
        line-height: var(--leading-normal);
        min-height: var(--space-6);
        margin-bottom: var(--space-2);
    }
    .site-icon {
        position: relative;
        display: grid;
        place-items: center;
        width: var(--space-6);
        height: var(--space-6);
        border-radius: var(--radius-sm);
        flex: none;
        color: var(--text-tertiary);
        background: var(--bg-elevated);
    }
    .source-favicon {
        position: absolute;
        width: var(--space-4);
        height: var(--space-4);
        border-radius: var(--space-1);
        background: var(--bg-elevated);
    }
    .source-site-name, .source-display-url {
        white-space: nowrap;
        text-overflow: ellipsis;
        overflow: hidden;
    }
    .source-site-name { font-weight: 500; max-width: 48%; }
    .source-display-url, .source-rank { color: var(--text-tertiary); }
    .source-rank { font-size: var(--text-xs); font-variant-numeric: tabular-nums; }
    .source-display-url::before { content: '·'; margin-right: var(--space-2); }
    .source-ai-button {
        flex: none;
        display: flex;
        align-items: center;
        gap: var(--space-1);
        min-height: var(--control-height);
        margin: calc(-1 * var(--space-2)) 0 calc(-1 * var(--space-2)) auto;
        padding-inline: var(--space-2);
        color: var(--accent);
        border-radius: var(--radius-md);
        font-weight: 500;
    }
    .source-ai-button:hover { background: var(--accent-subtle); }
    .source-ai-label { font-size: var(--text-ui); margin-bottom: var(--space-2); }
    .source-ai-panel { margin-top: var(--space-4); padding: var(--space-4); }
    .source-title {
        color: var(--accent);
        font-size: var(--text-xl);
        letter-spacing: var(--tracking-tight);
        line-height: 1.35;
        font-weight: 500;
        text-decoration: none;
        text-underline-offset: var(--space-1);
    }
    .source-title:hover { text-decoration: underline; }
    .source-snippet {
        display: -webkit-box;
        -webkit-line-clamp: 3;
        -webkit-box-orient: vertical;
        overflow: hidden;
        margin: var(--space-2) 0 0;
        font-size: var(--text-base);
        line-height: var(--leading-normal);
        color: var(--text-secondary);
    }
    .source-snippet mark {
        font-weight: 600;
        color: var(--text-primary);
        background: transparent;
    }
    .source-body:has(.source-thumb) {
        display: grid;
        grid-template-columns: minmax(0, 1fr) 6rem;
        min-height: 5rem;
        gap: var(--space-4);
    }
    .source-thumb[hidden], .source-favicon[hidden] { display: none; }
    .source-thumb {
        width: 100%;
        height: 5rem;
        border-radius: var(--radius-md);
        object-fit: cover;
    }
    .source-scroll-sentinel {
        min-height: var(--space-16);
        display: grid;
        place-items: center;
        font-size: var(--text-ui);
        color: var(--text-secondary);
        overflow-anchor: none;
    }
    .load-more { width: 100%; }
    .skeleton {
        display: grid;
        gap: var(--space-3);
        padding-block: var(--space-6);
    }
    .skeleton span { height: var(--space-4); }
    .skeleton span:first-child { width: 28%; }
    .skeleton span:nth-child(2) { width: 74%; height: var(--space-6); }
    .skeleton span:last-child { width: 84%; }
    .suggest-panel .panel-label { margin-bottom: var(--space-2); }
    .suggest-chip {
        display: flex;
        align-items: center;
        justify-content: space-between;
        text-align: start;
        gap: var(--space-3);
        width: 100%;
        min-height: var(--platform-bottom-nav-tap-target);
        padding-block: var(--space-3);
        border-bottom: 1px solid var(--border-default);
        color: var(--text-secondary);
        font-size: var(--text-base);
        line-height: var(--leading-normal);
    }
    .suggest-chip platform-icon { flex: none; color: var(--text-tertiary); }
    .suggest-chip:hover, .suggest-chip:hover platform-icon { color: var(--accent); }
    .provider-panel summary { cursor: pointer; line-height: var(--control-height); }
    .provider-chip, .provider-list {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: var(--space-2);
    }
    .provider-state {
        width: var(--space-2);
        height: var(--space-2);
        border-radius: 50%;
        background: var(--error);
    }
    .provider-chip[data-ok='true'] .provider-state { background: var(--success); }
    .search-hint {
        margin: var(--space-2) auto;
        width: var(--search-width);
        font-size: var(--text-ui);
        line-height: var(--leading-normal);
        text-align: center;
        color: var(--text-tertiary);
    }
    @media (max-width: 960px) {
        :host { --search-columns: minmax(0, 1fr); }
        .search-shell { row-gap: var(--space-2); }
        .search-shell .tool-row { justify-self: center; max-width: 28rem; }
        .results-wrap { row-gap: var(--space-5); margin-top: var(--space-5); }
        .side-column { display: contents; }
        .sources-panel { order: 2; }
        .provider-panel { order: 3; }
        .conversation summary { gap: var(--space-1); }

        .question-title { align-items: flex-start; }
        .question-title h1 { font-size: var(--text-2xl); margin-top: var(--space-1); }
        .search-head.is-active { padding-block: var(--space-2); }
        .answer-collapse { --overview-lines: 8; }
        .answer-panel { padding: var(--space-4); }
    }
    @media (max-width: 420px) {
        .copy-answer span { display: none; }
        .answer-actions { gap: var(--space-3); }
        .answer-actions .copy-answer { min-width: var(--control-height); }
    }
    @media (max-width: 640px) {
        .source-title { font-size: var(--text-lg); }
        .source-body:has(.source-thumb) { min-height: 4rem; grid-template-columns: minmax(0, 1fr) 4rem; gap: var(--space-2); }
        .source-thumb { height: 4rem; }
        .source-site-name { max-width: 40%; }
        .source-ai-button { padding-inline: var(--space-1); }
        .source-display-url { flex: 1; }
        .search-line { grid-template-columns: var(--space-8) minmax(0, 1fr) auto var(--control-height); }
        .search-line input[type='search'] { font-size: 1rem; }
    }
    @media (max-width: 960px) and (max-height: 480px) {
        .search-head:not(.is-active) { padding-block: var(--space-2); }
        .search-brand { display: none; }
        .search-title {
            font-size: var(--text-xl);
            margin-bottom: var(--space-2);
        }
        .search-head:not(.is-active) .search-shell { row-gap: var(--space-1); }
    }
    @media (prefers-reduced-motion: reduce) {
        .page[data-entry='landing'] .search-line, .stream-dot { animation: none; }
    }
    .answer-text > :first-child,
    .source-ai-markdown > :first-child {
        margin-top: 0;
    }

    .answer-text > :last-child,
    .source-ai-markdown > :last-child {
        margin-bottom: 0;
    }

    .answer-text p,
    .source-ai-markdown p {
        margin: 0 0 var(--space-4);
    }

    .answer-text h1,
    .answer-text h2,
    .answer-text h3,
    .answer-text h4,
    .source-ai-markdown h1,
    .source-ai-markdown h2,
    .source-ai-markdown h3,
    .source-ai-markdown h4 {
        margin: 18px 0 10px;
        color: var(--text-primary);
        font-family: var(--font-sans); letter-spacing: var(--tracking-tight);
        font-weight: 600;
        line-height: 1.18;
    }

    .answer-text h1,
    .answer-text h2 {
        font-size: var(--text-xl);
    }

    .answer-text h3,
    .answer-text h4,
    .source-ai-markdown h1,
    .source-ai-markdown h2,
    .source-ai-markdown h3,
    .source-ai-markdown h4 {
        font-size: var(--text-lg);
    }

    .answer-text ul,
    .answer-text ol,
    .source-ai-markdown ul,
    .source-ai-markdown ol {
        margin: 0 0 14px;
        padding-left: 22px;
    }

    .answer-text li,
    .source-ai-markdown li {
        margin: 6px 0;
    }

    .answer-text table,
    .source-ai-markdown table {
        width: 100%;
        margin: 14px 0;
        border-collapse: collapse;
        font-size: var(--text-ui);
        line-height: 1.42;
        display: block;
        overflow-x: auto;
    }

    .answer-text th,
    .answer-text td,
    .source-ai-markdown th,
    .source-ai-markdown td {
        padding: 9px 10px;
        border: 1px solid var(--glass-border-subtle);
        vertical-align: top;
    }

    .answer-text th,
    .source-ai-markdown th {
        color: var(--text-primary);
        background: var(--glass-tint-medium);
        font-weight: 600;
    }

    .answer-text a,
    .source-ai-markdown a {
        color: var(--accent);
        text-decoration: none;
    }

    .answer-text a:hover,
    .source-ai-markdown a:hover {
        text-decoration: underline;
    }

    .answer-text code,
    .source-ai-markdown code {
        border-radius: var(--radius-sm);
        padding: 2px 6px;
        background: var(--glass-tint-strong);
        font-family: var(--font-mono);
        font-size: 0.88em;
    }

    .answer-error {
        display: grid;
        gap: 12px;
        color: var(--text-primary);
    }

    .answer-error-main {
        display: grid;
        grid-template-columns: 34px minmax(0, 1fr);
        gap: 12px;
        align-items: start;
    }

    .answer-error-icon {
        width: 34px;
        height: 34px;
        display: grid;
        place-items: center;
        border-radius: 50%;
        color: var(--error);
        background: color-mix(in srgb, var(--error) 12%, transparent);
        box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--error) 20%, transparent);
    }

    .answer-error-copy {
        min-width: 0;
        display: grid;
        gap: 6px;
    }

    .answer-error-title {
        margin: 0;
        color: var(--text-primary);
        font-family: var(--font-sans); letter-spacing: var(--tracking-tight);
        font-size: var(--text-xl);
        font-weight: 600;
        line-height: 1.18;
    }

    .answer-error-text {
        margin: 0;
        color: var(--text-secondary);
        font-size: var(--text-ui);
        line-height: 1.48;
    }

    .answer-error-details {
        margin: 2px 0 0 46px;
        color: var(--text-secondary);
        font-size: var(--text-sm);
        line-height: 1.45;
    }

    .answer-error-details summary {
        width: fit-content;
        cursor: pointer;
    }

    .answer-error-code {
        margin: 8px 0 0;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
        color: var(--text-secondary);
        font: 12px/1.45 var(--font-mono);
    }

    .research-brief {
        margin: 0 0 14px;
        font-size: var(--text-ui);
        line-height: 1.55;
        color: var(--text-primary);
    }

    .research-timeline {
        display: flex;
        flex-direction: column;
        gap: 10px;
    }

    .research-step {
        display: flex;
        align-items: flex-start;
        gap: 10px;
        font-size: var(--text-sm);
        line-height: 1.4;
        color: var(--text-secondary);
    }

    .research-step .step-icon {
        flex: 0 0 auto;
        margin-top: 1px;
        color: var(--marketing-product-accent);
    }

    .research-step[data-active="true"] {
        color: var(--text-primary);
        font-weight: 600;
    }

    .research-subquestions {
        list-style: none;
        margin: 0;
        padding: 0;
        display: flex;
        flex-direction: column;
        gap: 6px;
    }

    .research-subquestions li {
        position: relative;
        padding-left: 16px;
        font-size: var(--text-sm);
        line-height: 1.45;
        color: var(--text-secondary);
    }

    .research-subquestions li::before {
        content: "";
        position: absolute;
        left: 2px;
        top: 8px;
        width: 5px;
        height: 5px;
        border-radius: 50%;
        background: var(--marketing-product-accent);
    }
`;
