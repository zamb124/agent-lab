import { publicSearchStyles, renderPublicSearchForm, type PublicSearchMode } from '../components/public-search-form.js';
import { html, css, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { repeat } from 'lit/directives/repeat.js';
import { PlatformPage } from '@platform/lib/base/PlatformPage.js';
import { markdownToHtml } from '@platform/lib/utils/markdown.js';
import { applyInlineCitations } from '@platform/lib/flow-ui/utils/citations.js';
import {
    setPendingPublicSearchRunFiles,
    takePendingPublicSearchFiles,
} from '../_helpers/public-search-files.js';
import { takePublicSearchLandingTransition } from '../_helpers/public-search-transition.js';
import { redirectToLogin } from '@platform/lib/utils/auth-redirect.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { marketingPageHostStyles } from '@platform/lib/styles/shared/marketing-section.styles.js';
import { bindInputVisibleInVisualViewport } from '@platform/lib/utils/ensure-input-visible-in-visual-viewport.js';
import '@platform/lib/components/platform-icon.js';
import '../components/landing/landing-header.js';
import '../components/landing/landing-footer.js';
import type {CSSResultGroup, PropertyDeclarations, PropertyValues, TemplateResult} from 'lit';
import type { ControllerFor } from '@platform/lib/base/use-resource.js';
import type { RouterState } from '@platform/lib/events/reducers/router.js';
import type { SelectController } from '@platform/lib/events/select-controller.js';

interface PublicSearchResult {
    title: string;
    url: string;
    snippet: string;
    display_url: string;
    provider: string;
    provider_rank: number;
    rank: number;
    score: number;
    published_at: string | null;
    source_type: string;
    site_name: string;
    favicon_url: string;
    preview_image_url: string;
}

interface PublicSearchProviderStatus {
    ok: boolean;
    results_count: number;
}

interface PublicSearchSuggestion {
    text: string;
}

interface PublicSearchInsight {
    url: string;
    relevance_hint: string;
}

interface PublicSearchResearchStep {
    phase: string;
    count: number;
    title: string;
}

interface PublicSearchResearchSource {
    index: number;
    url: string;
    title: string;
    snippet: string;
}

interface PublicSearchStream {
    run_id: string;
    query: string;
    mode: PublicSearchMode;
    phase: string;
    results: PublicSearchResult[];
    providers: Record<string, PublicSearchProviderStatus>;
    suggestions: PublicSearchSuggestion[];
    followups: PublicSearchSuggestion[];
    result_insights: PublicSearchInsight[];
    answer: string;
    completed: boolean;
    serp_cache_key: string;
    rank_stage: 'preview' | 'refined';
    total_count: number;
    has_more: boolean;
    page_limit: number;
    research_brief: string;
    research_sub_questions: string[];
    research_outline: string[];
    research_steps: PublicSearchResearchStep[];
    research_sources: PublicSearchResearchSource[];
    report: string;
}

function searchRecord(value: unknown, label: string): Record<string, unknown> {
    if (!isPlainRecord(value)) {
        throw new Error(`search-page: ${label} required`);
    }
    return value;
}

function searchString(value: unknown, label: string): string {
    if (typeof value !== 'string') {
        throw new Error(`search-page: ${label} must be a string`);
    }
    return value;
}

function searchNumber(value: unknown, label: string): number {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
        throw new Error(`search-page: ${label} must be a finite number`);
    }
    return value;
}

function searchBoolean(value: unknown, label: string): boolean {
    if (value !== true && value !== false) {
        throw new Error(`search-page: ${label} must be a boolean`);
    }
    return value;
}

function searchArray(value: unknown, label: string): unknown[] {
    if (!Array.isArray(value)) {
        throw new Error(`search-page: ${label} must be an array`);
    }
    return value;
}

function isPublicSearchMode(value: unknown): value is PublicSearchMode {
    return value === 'quick' || value === 'deep' || value === 'research';
}

function searchMode(value: unknown, label: string): PublicSearchMode {
    if (!isPublicSearchMode(value)) {
        throw new Error(`search-page: ${label} is invalid`);
    }
    return value;
}

function searchRankStage(value: unknown): 'preview' | 'refined' {
    if (value === 'preview' || value === 'refined') {
        return value;
    }
    throw new Error('search-page: rank_stage is invalid');
}

function searchNullableString(value: unknown, label: string): string | null {
    if (value === null) {
        return null;
    }
    return searchString(value, label);
}

function searchResult(value: unknown, index: number): PublicSearchResult {
    const item = searchRecord(value, `results[${index}]`);
    return {
        title: searchString(item.title, `results[${index}].title`),
        url: searchString(item.url, `results[${index}].url`),
        snippet: searchString(item.snippet, `results[${index}].snippet`),
        display_url: searchString(item.display_url, `results[${index}].display_url`),
        provider: searchString(item.provider, `results[${index}].provider`),
        provider_rank: searchNumber(item.provider_rank, `results[${index}].provider_rank`),
        rank: searchNumber(item.rank, `results[${index}].rank`),
        score: searchNumber(item.score, `results[${index}].score`),
        published_at: searchNullableString(item.published_at, `results[${index}].published_at`),
        source_type: searchString(item.source_type, `results[${index}].source_type`),
        site_name: searchString(item.site_name, `results[${index}].site_name`),
        favicon_url: searchString(item.favicon_url, `results[${index}].favicon_url`),
        preview_image_url: searchString(item.preview_image_url, `results[${index}].preview_image_url`),
    };
}

function searchProviders(value: unknown): Record<string, PublicSearchProviderStatus> {
    const providers = searchRecord(value, 'stream.providers');
    const statuses: Record<string, PublicSearchProviderStatus> = {};
    for (const [name, raw] of Object.entries(providers)) {
        const status = searchRecord(raw, `providers.${name}`);
        statuses[name] = {
            ok: searchBoolean(status.ok, `providers.${name}.ok`),
            results_count: searchNumber(status.results_count, `providers.${name}.results_count`),
        };
    }
    return statuses;
}

function searchSuggestions(value: unknown, label: string): PublicSearchSuggestion[] {
    return searchArray(value, label).map((item, index) => {
        const suggestion = searchRecord(item, `${label}[${index}]`);
        return { text: searchString(suggestion.text, `${label}[${index}].text`) };
    });
}

function searchInsight(value: unknown, index: number): PublicSearchInsight {
    const item = searchRecord(value, `result_insights[${index}]`);
    return {
        url: searchString(item.url, `result_insights[${index}].url`),
        relevance_hint: searchString(item.relevance_hint, `result_insights[${index}].relevance_hint`),
    };
}

function searchStringArray(value: unknown, label: string): string[] {
    return searchArray(value, label).map((item, index) => searchString(item, `${label}[${index}]`));
}

function searchResearchStep(value: unknown, index: number): PublicSearchResearchStep {
    const item = searchRecord(value, `research_steps[${index}]`);
    return {
        phase: searchString(item.phase, `research_steps[${index}].phase`),
        count: searchNumber(item.count, `research_steps[${index}].count`),
        title: searchString(item.title, `research_steps[${index}].title`),
    };
}

function searchResearchSource(value: unknown, index: number): PublicSearchResearchSource {
    const item = searchRecord(value, `research_sources[${index}]`);
    return {
        index: searchNumber(item.index, `research_sources[${index}].index`),
        url: searchString(item.url, `research_sources[${index}].url`),
        title: searchString(item.title, `research_sources[${index}].title`),
        snippet: searchString(item.snippet, `research_sources[${index}].snippet`),
    };
}

function readPublicSearchStream(value: unknown): PublicSearchStream {
    const stream = searchRecord(value, 'stream');
    return {
        run_id: searchString(stream.run_id, 'stream.run_id'),
        query: searchString(stream.query, 'stream.query'),
        mode: searchMode(stream.mode, 'stream.mode'),
        phase: searchString(stream.phase, 'stream.phase'),
        results: searchArray(stream.results, 'stream.results').map((item, index) => searchResult(item, index)),
        providers: searchProviders(stream.providers),
        suggestions: searchSuggestions(stream.suggestions, 'stream.suggestions'),
        followups: searchSuggestions(stream.followups, 'stream.followups'),
        result_insights: searchArray(stream.result_insights, 'stream.result_insights').map((item, index) => searchInsight(item, index)),
        answer: searchString(stream.answer, 'stream.answer'),
        completed: searchBoolean(stream.completed, 'stream.completed'),
        serp_cache_key: searchString(stream.serp_cache_key, 'stream.serp_cache_key'),
        rank_stage: searchRankStage(stream.rank_stage),
        total_count: searchNumber(stream.total_count, 'stream.total_count'),
        has_more: searchBoolean(stream.has_more, 'stream.has_more'),
        page_limit: searchNumber(stream.page_limit, 'stream.page_limit'),
        research_brief: searchString(stream.research_brief, 'stream.research_brief'),
        research_sub_questions: searchStringArray(stream.research_sub_questions, 'stream.research_sub_questions'),
        research_outline: searchStringArray(stream.research_outline, 'stream.research_outline'),
        research_steps: searchArray(stream.research_steps, 'stream.research_steps').map((item, index) => searchResearchStep(item, index)),
        research_sources: searchArray(stream.research_sources, 'stream.research_sources').map((item, index) => searchResearchSource(item, index)),
        report: searchString(stream.report, 'stream.report'),
    };
}

export class PublicSearchPage extends PlatformPage {
    static i18nNamespace = 'landing';

    static override properties: PropertyDeclarations = {
        _query: { state: true },
        _mode: { state: true },
        _selectedFiles: { state: true },
        _preparingFiles: { state: true },
        _serpLoadBlocked: { state: true },
        _entryAnimation: { state: true },
        _answerExpanded: { state: true },
        _answerOverflow: { state: true },
        _activeCitation: { state: true },
    };
    declare _query: string;
    declare _mode: string;
    declare _selectedFiles: File[];
    declare _preparingFiles: boolean;
    declare _serpLoadBlocked: boolean;
    declare _entryAnimation: string;
    declare _answerExpanded: boolean;
    declare _answerOverflow: boolean;
    declare _activeCitation: number;

    static override styles: CSSResultGroup = [
        PlatformPage.styles,
        marketingPageHostStyles,
        publicSearchStyles,
        css`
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
                padding-top: 16svh;
                background: radial-gradient(ellipse at center, var(--accent-subtle), transparent 65%);
            }
            .search-title {
                margin: 0 0 var(--space-8);
                font-size: var(--text-display-md);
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
                outline: 2px solid var(--accent);
                outline-offset: 2px;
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
            .search-shell .mode-chip span { overflow-wrap: normal; }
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
                margin-block: var(--space-8) var(--space-16);
                overflow-wrap: anywhere;
            }
            .primary-column, .side-column {
                display: grid;
                grid-template-columns: minmax(0, 1fr);
                gap: var(--space-6);
                min-width: 0;
            }
            .side-column {
                position: sticky;
                top: 7rem;
            }
            @media (min-width: 961px) {
                .side-column:has(.is-expanded) {
                    max-height: calc(100svh - 8rem);
                    overflow-y: auto;
                }
            }
            .side-column:has(.research-timeline),
            .page:has(.file-list) .side-column { position: static; }
            .panel-label, .source-site-row, .source-ai-label, .source-head, .panel-refining {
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
            .answer-collapse:not(.is-expanded) {
                max-height: 19rem;
                overflow: hidden;
            }
            .answer-collapse.is-collapsed {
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
            .answer-toggle { margin: var(--space-2) auto calc(-1 * var(--space-3)); }
            .answer-toggle:hover, .load-more:hover { color: var(--accent-hover); }
            .answer-citation {
                display: inline-grid;
                place-items: center;
                min-width: var(--space-5);
                min-height: var(--space-5);
                border-radius: var(--radius-sm);
                background: color-mix(in srgb, var(--accent) 16%, transparent);
                margin-inline: 1px;
                font-size: var(--text-xs);
                vertical-align: text-top;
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
            .panel-count, .panel-refining, .provider-panel {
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
                .side-column > .answer-panel { order: -1; }
                .search-head.is-active { padding-block: var(--space-2); }
                .answer-collapse:not(.is-expanded) { max-height: 12rem; }
                .answer-panel { padding: var(--space-4); }
            }
            @media (max-width: 640px) {
                .source-title { font-size: var(--text-lg); }
                .source-body:has(.source-thumb) { min-height: 4rem; grid-template-columns: minmax(0, 1fr) 4rem; gap: var(--space-2); }
                .source-thumb { height: 4rem; }
                .source-site-name { max-width: 40%; }
                .source-ai-button { padding-inline: var(--space-1); }
                .source-display-url { flex: 1; }
                .panel-refining { font-size: var(--text-xs); }
                .search-line { grid-template-columns: var(--space-8) minmax(0, 1fr) auto var(--control-height); }
                .search-line input[type='search'] { font-size: 1rem; }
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
                margin: 0 0 14px;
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
                letter-spacing: 0;
            }

            .answer-text h1,
            .answer-text h2 {
                font-size: 21px;
            }

            .answer-text h3,
            .answer-text h4,
            .source-ai-markdown h1,
            .source-ai-markdown h2,
            .source-ai-markdown h3,
            .source-ai-markdown h4 {
                font-size: 18px;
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
                font-size: 15px;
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
                font-size: 22px;
                font-weight: 600;
                line-height: 1.18;
                letter-spacing: 0;
            }

            .answer-error-text {
                margin: 0;
                color: var(--text-secondary);
                font-size: 15px;
                line-height: 1.48;
            }

            .answer-error-details {
                margin: 2px 0 0 46px;
                color: var(--text-secondary);
                font-size: 13px;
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
                font-size: 15px;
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
                font-size: 13px;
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
                font-size: 13px;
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

            .research-report .answer-text {
                font-size: 15px;
                line-height: 1.65;
            }

            .research-report table {
                border-collapse: collapse;
                width: 100%;
                margin: 12px 0;
                font-size: 13.5px;
            }

            .research-report th,
            .research-report td {
                border: 1px solid var(--glass-border-medium);
                padding: 6px 10px;
                text-align: left;
            }
        `,
    ];

    constructor() {
        super();
        this._search = this.useOp('frontend/public_search_run');
        this._serpMore = this.useOp('frontend/public_search_serp_more');
        this._serpClick = this.useOp('frontend/public_search_serp_click');
        this._sourceDescribe = this.useOp('frontend/public_search_source_describe');
        this._route = this.select((state) => state.router);
        this._query = '';
        this._mode = 'quick';
        this._selectedFiles = [];
        this._preparingFiles = false;
        this._entryAnimation = 'direct';
        this._answerExpanded = false;
        this._answerOverflow = false;
        this._activeCitation = 0;
        this._lastRouteSig = '';
        this._runSeq = 0;
        this._serpObserver = null;
        this._serpObservedSentinel = null;
        this._serpLoadBlocked = false;
        this._lastSerpCacheKey = '';
        this._releaseSearchInputViewport = null;
    }
    private _search: ControllerFor<'frontend/public_search_run'>;
    private _serpMore: ControllerFor<'frontend/public_search_serp_more'>;
    private _serpClick: ControllerFor<'frontend/public_search_serp_click'>;
    private _sourceDescribe: ControllerFor<'frontend/public_search_source_describe'>;
    private _route: SelectController<RouterState>;
    private _lastRouteSig: string;
    private _runSeq: number;
    private _serpObserver: IntersectionObserver | null;
    private _serpObservedSentinel: HTMLElement | null;
    private _lastSerpCacheKey: string;
    private _answerObserver: ResizeObserver | null = null;
    private _observedAnswer: HTMLElement | null = null;
    private _releaseSearchInputViewport: (() => void) | null;


    override firstUpdated(changedProperties: PropertyValues<this>): void {
        super.firstUpdated(changedProperties);
        this._bindSearchInputViewport();
    }

    _bindSearchInputViewport() {
        const root = this.renderRoot;
        if (!root) {
            return;
        }
        const input = root.querySelector('[data-role="public-search-input"]');
        if (!(input instanceof HTMLInputElement)) {
            return;
        }
        if (this._releaseSearchInputViewport !== null) {
            this._releaseSearchInputViewport();
        }
        this._releaseSearchInputViewport = bindInputVisibleInVisualViewport(input);
    }

    override connectedCallback(): void {
        super.connectedCallback();
        const pendingFiles = takePendingPublicSearchFiles();
        if (pendingFiles.length > 0) {
            this._selectedFiles = pendingFiles;
        }
        this._syncFromRoute();
    }

    override disconnectedCallback(): void {
        super.disconnectedCallback();
        if (this._releaseSearchInputViewport !== null) {
            this._releaseSearchInputViewport();
            this._releaseSearchInputViewport = null;
        }
        this._answerObserver?.disconnect();
        this._observedAnswer = null;
        if (this._serpObserver !== null) {
            this._serpObserver.disconnect();
            this._serpObserver = null;
            this._serpObservedSentinel = null;
        }
    }

    override updated(changedProperties: PropertyValues<this>): void {
        super.updated(changedProperties);
        this._syncFromRoute();
        const stream = this._searchStream();
        if (stream.serp_cache_key !== this._lastSerpCacheKey) {
            this._lastSerpCacheKey = stream.serp_cache_key;
            this._serpLoadBlocked = false;
        }
        this._ensureSerpSentinelObserver(stream);
        const answer = this.renderRoot.querySelector('.answer-collapse .answer-text');
        if (answer !== this._observedAnswer) {
            this._answerObserver?.disconnect();
            this._observedAnswer = null;
            if (answer instanceof HTMLElement) {
                this._observedAnswer = answer;
                if (!this._answerObserver) {
                    this._answerObserver = new ResizeObserver(() => this._measureAnswerOverflow());
                }
                this._answerObserver.observe(answer);
                if (answer.parentElement) this._answerObserver.observe(answer.parentElement);
            }
        }
    }

    _measureAnswerOverflow() {
        const box = this._observedAnswer?.parentElement;
        if (box && !this._answerExpanded) {
            this._answerOverflow = box.scrollHeight > box.clientHeight;
        }
    }

    _syncFromRoute() {
        const route = this._route.value;
        if (!route || route.routeKey !== 'search') {
            return;
        }
        const search = typeof route.search === 'string' ? route.search : '';
        const params = new URLSearchParams(search);
        const rawQuery = params.get('q');
        const query = typeof rawQuery === 'string' ? rawQuery.trim() : '';
        const rawMode = params.get('mode');
        const mode = typeof rawMode === 'string' && this._isMode(rawMode) ? rawMode : 'quick';
        const sig = `${query}\n${mode}`;
        if (sig === this._lastRouteSig) {
            return;
        }
        this._lastRouteSig = sig;
        this._query = query;
        this._mode = mode;
        if (query !== '') {
            this._entryAnimation = takePublicSearchLandingTransition(query, mode) ? 'landing' : 'direct';
            void this._runSearch(query, mode);
        } else {
            this._entryAnimation = 'direct';
            this._search.reset(null);
        }
    }

    _searchStream(): PublicSearchStream {
        const stream: unknown = this._search.state.stream;
        return readPublicSearchStream(stream);
    }

    _isMode(value: unknown): value is PublicSearchMode {
        return isPublicSearchMode(value);
    }

    _isStreamActive(stream: PublicSearchStream) {
        return stream.phase !== 'idle' || this._search.busy || stream.results.length > 0;
    }

    _submit(event: Event) {
        event.preventDefault();
        if (this._preparingFiles) {
            return;
        }
        const query = this._query.trim();
        if (query === '') {
            if (this._selectedFiles.length > 0) {
                this.toast('search_page.file_query_required', { type: 'warning' });
            }
            return;
        }
        const mode = this._mode;
        const search = `?q=${encodeURIComponent(query)}&mode=${encodeURIComponent(mode)}`;
        const sig = `${query}\n${mode}`;
        if (sig === this._lastRouteSig) {
            void this._runSearch(query, mode);
            return;
        }
        this.navigate('search', {}, { search });
    }

    async _runSearch(query: string, mode: string) {
        if (this._preparingFiles) {
            return;
        }
        this._answerExpanded = false;
        this._answerOverflow = false;
        this._activeCitation = 0;
        this._serpLoadBlocked = false;
        this._runSeq += 1;
        const runId = `public_search_${Date.now().toString(36)}_${this._runSeq.toString(36)}`;
        this._preparingFiles = true;
        try {
            setPendingPublicSearchRunFiles(this._selectedFiles);
            this._preparingFiles = false;
            void this._search.run({ run_id: runId, query, mode });
        } catch (error) {
            this._preparingFiles = false;
            this.toast('search_page.file_upload_error', {
                type: 'error',
                vars: { message: this._fileErrorMessage(error) },
            });
        }
    }

    _fileErrorMessage(error: unknown) {
        if (error instanceof Error && typeof error.message === 'string' && error.message !== '') {
            return error.message;
        }
        return String(error);
    }

    _markdownTemplate(text: string) {
        return unsafeHTML(markdownToHtml(text));
    }

    _answerTemplate(stream: PublicSearchStream) {
        let out = markdownToHtml(stream.answer);
        if (stream.results.length > 0) {
            const results = stream.results;
            out = applyInlineCitations(out, (index) => {
                if (!Number.isInteger(index) || index < 1 || index > results.length) {
                    return null;
                }
                const result = results[index - 1];
                if (result === undefined || !/^https?:\/\//.test(result.url)) {
                    return null;
                }
                return { url: result.url, label: result.title };
            });
        }
        return unsafeHTML(out);
    }

    _citationRankFromEvent(event: Event) {
        for (const node of event.composedPath()) {
            if (node instanceof HTMLElement && node.hasAttribute('data-citation')) {
                const value = Number(node.getAttribute('data-citation'));
                return Number.isInteger(value) && value > 0 ? value : 0;
            }
        }
        return 0;
    }

    _onAnswerClick(event: Event) {
        const rank = this._citationRankFromEvent(event);
        if (rank === 0) {
            return;
        }
        const stream = this._searchStream();
        const result = stream.results[rank - 1];
        if (rank > stream.results.length || result === undefined) {
            return;
        }
        this._reportSourceClick(stream, result, rank - 1);
    }

    _onAnswerPointer(event: Event) {
        const rank = this._citationRankFromEvent(event);
        if (rank !== this._activeCitation) {
            this._activeCitation = rank;
        }
    }

    _onAnswerPointerLeave() {
        if (this._activeCitation !== 0) {
            this._activeCitation = 0;
        }
    }

    _toggleAnswerExpand() {
        this._answerExpanded = !this._answerExpanded;
    }

    _insightForUrl(stream: PublicSearchStream, url: string) {
        for (const insight of stream.result_insights) {
            if (insight.url === url) {
                return insight;
            }
        }
        return null;
    }

    _suggest(text: string) {
        if (this._preparingFiles) {
            return;
        }
        this._query = text;
        const search = `?q=${encodeURIComponent(text)}&mode=${encodeURIComponent(this._mode)}`;
        this.navigate('search', {}, { search });
    }

    _describeSource(stream: PublicSearchStream, result: PublicSearchResult) {
        if (this._sourceDescribe.busy) {
            return;
        }
        this._runSeq += 1;
        const runId = `public_search_source_${Date.now().toString(36)}_${this._runSeq.toString(36)}`;
        void this._sourceDescribe.run({
            run_id: runId,
            query: stream.query,
            source: result,
        });
    }

    _renderComposer() {
        return renderPublicSearchForm({
            query: this._query,
            mode: this._mode,
            placeholder: this.t('search_page.placeholder'),
            files: this._selectedFiles,
            preparing: this._preparingFiles,
            inlineFiles: true,
            t: (key) => this.t(key),
            onInput: (value) => { this._query = value; },
            onMode: (mode) => { this._mode = mode; },
            onFiles: (files) => { this._selectedFiles = files; },
            onFileError: (message) => this.toast('search_page.file_upload_error', { type: 'error', vars: { message } }),
            onSubmit: this._submit,
        });
    }

    _normalizeSearchErrorKind(kind: string) {
        if (
            kind === 'search_timeout'
            || kind === 'search_service_unavailable'
            || kind === 'search_runtime_unavailable'
            || kind === 'search_stream_incomplete'
            || kind === 'search_quota_exhausted'
            || kind === 'search_failed'
        ) {
            return kind;
        }
        return 'search_failed';
    }

    _searchErrorTitleKey(kind: string) {
        const errorKind = this._normalizeSearchErrorKind(kind);
        if (errorKind === 'search_timeout') {
            return 'search_page.error_timeout_title';
        }
        if (errorKind === 'search_service_unavailable') {
            return 'search_page.error_service_title';
        }
        if (errorKind === 'search_runtime_unavailable') {
            return 'search_page.error_runtime_title';
        }
        if (errorKind === 'search_stream_incomplete') {
            return 'search_page.error_stream_title';
        }
        if (errorKind === 'search_quota_exhausted') {
            return 'search_page.quota_exhausted_title';
        }
        return 'search_page.error_generic_title';
    }

    _searchErrorTextKey(kind: string) {
        const errorKind = this._normalizeSearchErrorKind(kind);
        if (errorKind === 'search_timeout') {
            return 'search_page.error_timeout_text';
        }
        if (errorKind === 'search_service_unavailable') {
            return 'search_page.error_service_text';
        }
        if (errorKind === 'search_runtime_unavailable') {
            return 'search_page.error_runtime_text';
        }
        if (errorKind === 'search_stream_incomplete') {
            return 'search_page.error_stream_text';
        }
        if (errorKind === 'search_quota_exhausted') {
            return 'search_page.quota_exhausted_text';
        }
        return 'search_page.error_generic_text';
    }

    _searchErrorDetail() {
        const detail = this._search.state.error_detail;
        if (typeof detail !== 'string') {
            throw new Error('PublicSearchPage: search error_detail must be string');
        }
        return detail;
    }

    _retrySearch() {
        if (this._preparingFiles) {
            return;
        }
        const query = this._query.trim();
        if (query === '') {
            return;
        }
        void this._runSearch(query, this._mode);
    }

    _loginFromQuota() {
        redirectToLogin();
    }

    _renderSearchError() {
        const errorKind = this._search.state.error_kind;
        if (typeof errorKind !== 'string') {
            throw new Error('PublicSearchPage: search error_kind must be string');
        }
        const kind = this._normalizeSearchErrorKind(errorKind);
        const detail = this._searchErrorDetail();
        const isQuotaExhausted = kind === 'search_quota_exhausted';
        return html`
            <section class="answer-panel" data-state="error">
                <div class="answer-error">
                    <div class="answer-error-main">
                        <span class="answer-error-icon">
                            <platform-icon name="notification-warning" size="18"></platform-icon>
                        </span>
                        <div class="answer-error-copy">
                            <h2 class="answer-error-title">${this.t(this._searchErrorTitleKey(kind))}</h2>
                            <p class="answer-error-text">${this.t(this._searchErrorTextKey(kind))}</p>
                            ${isQuotaExhausted
                                ? html`
                                    <button class="answer-error-action" type="button" @click=${this._loginFromQuota}>
                                        ${this.t('search_page.quota_exhausted_login')}
                                    </button>
                                `
                                : html`
                                    <button class="answer-error-action" type="button" @click=${this._retrySearch}>
                                        ${this.t('search_page.error_retry')}
                                    </button>
                                `}
                        </div>
                    </div>
                    ${!isQuotaExhausted && detail !== ''
                        ? html`
                            <details class="answer-error-details">
                                <summary>${this.t('search_page.error_details')}</summary>
                                <pre class="answer-error-code">${detail}</pre>
                            </details>
                        `
                        : nothing}
                </div>
            </section>
        `;
    }

    _renderAnswer(stream: PublicSearchStream) {
        const error = this._search.error;
        if (typeof error === 'string' && error !== '') {
            return this._renderSearchError();
        }
        const hasAnswer = stream.answer.trim() !== '';
        const streaming = !stream.completed;
        const collapsed = this._answerOverflow && !this._answerExpanded;
        return html`
            <section class="answer-panel">
                <h2 class="panel-label">
                    <span class="answer-mark"><platform-icon name="sparkle" size="20"></platform-icon></span>
                    <span>${this.t('search_page.ai_overview_label')}</span>
                    ${streaming ? html`<span class="stream-dot"></span>` : nothing}
                </h2>
                <div id="search-overview" class="answer-collapse ${this._answerExpanded ? 'is-expanded' : collapsed ? 'is-collapsed' : ''}">
                    ${hasAnswer
                        ? html`
                            <div
                                class="answer-text"
                                data-role="answer-text"
                                @click=${this._onAnswerClick}
                                @pointerover=${this._onAnswerPointer}
                                @pointerleave=${this._onAnswerPointerLeave}
                            >${this._answerTemplate(stream)}</div>
                        `
                        : html`<div class="answer-placeholder">${this.t('search_page.answer_pending')}</div>`}
                </div>
                ${this._answerOverflow ? html`
                    <button class="answer-toggle" type="button" aria-controls="search-overview" aria-expanded=${String(this._answerExpanded)} @click=${this._toggleAnswerExpand}>
                        ${this._answerExpanded ? this.t('search_page.answer_show_less') : this.t('search_page.answer_show_full')}
                        <platform-icon name=${this._answerExpanded ? 'chevron-up' : 'chevron-down'} size="14"></platform-icon>
                    </button>
                ` : nothing}
            </section>
        `;
    }

    _renderSourceAiDescription(result: PublicSearchResult) {
        const descriptions = this._sourceDescribe.state.descriptions;
        const activeUrl = this._sourceDescribe.state.active_url;
        if (!isPlainRecord(descriptions)) {
            return nothing;
        }
        const description = descriptions[result.url];
        const isActive = activeUrl === result.url;
        if (isActive && typeof this._sourceDescribe.error === 'string' && this._sourceDescribe.error !== '') {
            return html`
                <div class="source-ai-panel">
                    <p class="source-ai-label">
                        <platform-icon name="notification-error" size="13"></platform-icon>
                        <span>AI</span>
                    </p>
                    <div class="source-ai-markdown">${this._sourceDescribe.error}</div>
                </div>
            `;
        }
        if (!isPlainRecord(description)) {
            return nothing;
        }
        if (typeof description.answer !== 'string') {
            throw new Error('search-page: source description answer required');
        }
        const answer = description.answer;
        const activity = typeof description.activity === 'string' ? description.activity : '';
        const completed = description.completed === true;
        const hasAnswer = answer.trim() !== '';
        if (!hasAnswer && !completed && this._sourceDescribe.busy) {
            return html`
                <div class="source-ai-panel">
                    <p class="source-ai-label"><span class="stream-dot"></span><span>AI</span></p>
                    <div class="source-ai-markdown">${activity}</div>
                </div>
            `;
        }
        if (!hasAnswer) {
            return nothing;
        }
        return html`
            <div class="source-ai-panel">
                <p class="source-ai-label">
                    ${completed ? html`<platform-icon name="check" size="13"></platform-icon>` : html`<span class="stream-dot"></span>`}
                    <span>AI</span>
                </p>
                <div class="source-ai-markdown">
                    ${this._markdownTemplate(answer)}
                </div>
            </div>
        `;
    }

    _onImageError(event: Event) {
        if (event.currentTarget instanceof HTMLImageElement) {
            event.currentTarget.hidden = true;
        }
    }

    _canLoadMore(stream: PublicSearchStream) {
        return stream.has_more && stream.serp_cache_key !== ''
            && (stream.rank_stage === 'refined' || stream.completed);
    }

    _ensureSerpSentinelObserver(stream: PublicSearchStream) {
        const sentinel = this.renderRoot.querySelector('.source-scroll-sentinel');
        const shouldObserve = this._canLoadMore(stream)
            && !this._serpLoadBlocked
            && !this._serpMore.busy;

        if (!(sentinel instanceof HTMLElement) || !shouldObserve) {
            if (this._serpObserver !== null && this._serpObservedSentinel !== null) {
                this._serpObserver.unobserve(this._serpObservedSentinel);
                this._serpObservedSentinel = null;
            }
            return;
        }

        if (this._serpObserver === null) {
            this._serpObserver = new IntersectionObserver((entries) => {
                if (entries.some((entry) => entry.isIntersecting && entry.target === this._serpObservedSentinel)) {
                    void this._loadMoreSerp();
                }
            }, { root: null, rootMargin: '240px 0px', threshold: 0 });
        }

        if (this._serpObservedSentinel === sentinel) {
            return;
        }

        if (this._serpObservedSentinel !== null) {
            this._serpObserver.unobserve(this._serpObservedSentinel);
        }
        this._serpObservedSentinel = sentinel;
        this._serpObserver.observe(sentinel);
    }

    async _loadMoreSerp() {
        const stream = this._searchStream();
        if (!this._canLoadMore(stream) || this._serpMore.busy) {
            return;
        }
        this._serpLoadBlocked = false;
        if (stream.page_limit <= 0) {
            throw new Error('search-page: page_limit must be positive');
        }
        const result = await this._serpMore.run({
            run_id: stream.run_id,
            serp_cache_key: stream.serp_cache_key,
            offset: stream.results.length,
            limit: stream.page_limit,
            mode: stream.mode,
        });
        const current = this._searchStream();
        if (result === null && current.run_id === stream.run_id && current.serp_cache_key === stream.serp_cache_key) {
            this._serpLoadBlocked = true;
        }
    }

    _reportSourceClick(stream: PublicSearchStream, result: PublicSearchResult, index: number) {
        if (stream.query === '') {
            return;
        }
        const position = result.rank > 0 ? result.rank : index + 1;
        void this._serpClick.run({
            query: stream.query,
            mode: stream.mode,
            url: result.url,
            position,
            provider: result.provider,
            search_index_id: '',
            serp_cache_key: stream.serp_cache_key,
        });
    }

    // ts_headline выделяет совпадения парными **. Остальной текст сниппета
    // выводим как текст, без блочного Markdown и удалённых изображений.
    _renderSnippet(snippet: string) {
        return snippet.split(/\*\*([^*]+)\*\*/g).map((part, index) =>
            index % 2 === 1 ? html`<mark>${part}</mark>` : part,
        );
    }

    _renderSource(stream: PublicSearchStream, result: PublicSearchResult, index: number) {
        const insight = this._insightForUrl(stream, result.url);
        const activeUrl = this._sourceDescribe.state.active_url;
        const describing = this._sourceDescribe.busy && activeUrl === result.url;
        const site = result.site_name !== '' ? result.site_name : result.display_url;
        const rank = result.rank > 0 ? result.rank : index + 1;
        const preview = result.preview_image_url;
        const showPreview = preview !== '' && preview !== result.favicon_url && !/(?:favicon|[\/_-]logo[.\/_-]|\.ico(?:[?#]|$))/i.test(preview);
        const describe = this.t('search_page.describe_source', { title: result.title });
        return html`
            <article class=${this._activeCitation === rank ? 'source-card is-cited' : 'source-card'} data-rank=${rank} data-url=${result.url}>
                <div class="source-site-row">
                    <span class="site-icon">
                        <platform-icon name="globe" size="15"></platform-icon>
                        ${result.favicon_url ? html`
                            <img class="source-favicon" src=${result.favicon_url} alt="" loading="lazy"
                                referrerpolicy="no-referrer" @error=${this._onImageError}>
                        ` : nothing}
                    </span>
                    <span class="source-site-name" title=${site}>${site}</span>
                    ${result.display_url && result.display_url !== site ? html`
                        <span class="source-display-url" title=${result.display_url}>${result.display_url}</span>
                    ` : nothing}
                    <span class="source-rank" title=${insight === null ? nothing : insight.relevance_hint}>[${rank}]</span>
                    <button type="button" class="source-ai-button" title=${describe} aria-label=${describe}
                        ?disabled=${this._sourceDescribe.busy} @click=${() => this._describeSource(stream, result)}>
                        ${describing ? html`<span class="stream-dot"></span>` : html`<platform-icon name="sparkle" size="15"></platform-icon>`}
                        ${this.t('search_page.summary')}
                    </button>
                </div>
                <div class="source-body">
                    <div>
                        <a class="source-title" href=${result.url} target="_blank" rel="noopener noreferrer"
                            @click=${() => this._reportSourceClick(stream, result, index)}>${result.title}</a>
                        ${result.snippet.trim() ? html`<p class="source-snippet">${this._renderSnippet(result.snippet)}</p>` : nothing}
                    </div>
                    ${showPreview ? html`
                        <img class="source-thumb" src=${preview} alt="" loading="lazy"
                            referrerpolicy="no-referrer" @error=${this._onImageError}>
                    ` : nothing}
                </div>
                ${this._renderSourceAiDescription(result)}
            </article>
        `;
    }

    _renderSkeletons() {
        return Array.from({ length: 3 }, () => html`
            <div class="skeleton" aria-hidden="true">
                <span class="motion-skeleton"></span>
                <span class="motion-skeleton"></span>
                <span class="motion-skeleton"></span>
                <span class="motion-skeleton"></span>
            </div>
        `);
    }

    _renderPagination(stream: PublicSearchStream) {
        if (!this._canLoadMore(stream)) return nothing;
        return html`
            <div class="source-scroll-sentinel" aria-live="polite">
                ${this._serpLoadBlocked ? html`<span>${this.t('search_page.load_more_error')}</span>` : nothing}
                <button type="button" class="load-more" ?disabled=${this._serpMore.busy} @click=${this._loadMoreSerp}>
                    ${this._serpMore.busy ? this.t('search_page.loading_more') : this.t('search_page.load_more')}
                </button>
            </div>
        `;
    }

    _renderSources(stream: PublicSearchStream) {
        const count = stream.results.length;
        if (!count && !this._search.busy && !stream.completed) return nothing;
        return html`
            <section class="sources-panel">
                <h2 class="panel-label">
                    <platform-icon name="globe" size="18"></platform-icon>
                    ${this.t('search_page.sources_label')}
                    ${stream.rank_stage === 'preview' && !stream.completed ? html`
                        <span class="panel-refining"><span class="stream-dot"></span>${this.t('search_page.refining_order')}</span>
                    ` : nothing}
                    ${stream.total_count > 0 ? html`
                        <span class="panel-count">${this.t('search_page.results_shown_of_total', {
                            shown: String(count), total: String(stream.total_count),
                        })}</span>
                    ` : nothing}
                </h2>
                <div class="source-list">
                    ${count === 0 ? (this._search.busy ? this._renderSkeletons() : html`<p>${this.t('search_page.no_results')}</p>`) : nothing}
                    ${repeat(stream.results, (result) => result.url, (result, index) => this._renderSource(stream, result, index))}
                </div>
                ${this._renderPagination(stream)}
            </section>
        `;
    }

    _renderProviders(stream: PublicSearchStream) {
        const providers: { name: string; ok: boolean; resultsCount: number }[] = [];
        for (const [name, status] of Object.entries(stream.providers)) {
            providers.push({
                name,
                ok: status.ok,
                resultsCount: status.results_count,
            });
        }
        if (providers.length === 0) {
            return html``;
        }
        return html`
            <details class="provider-panel">
                <summary>${this.t('search_page.providers_label')}</summary>
                <div class="provider-list">
                    ${providers.map((provider) => html`
                        <span class="provider-chip" data-ok=${provider.ok ? 'true' : 'false'}>
                            <span class="provider-state"></span>
                            <span>${provider.name}</span>
                            <span class="provider-count">${provider.resultsCount}</span>
                        </span>
                    `)}
                </div>
            </details>
        `;
    }

    _renderSuggestions(stream: PublicSearchStream) {
        const query = stream.query.trim().toLowerCase();
        const seen = new Set<string>();
        const suggestions: string[] = [];
        for (const item of [...stream.followups, ...stream.suggestions]) {
            const text = item.text.trim();
            const key = text.toLowerCase();
            if (text.length === 0 || seen.has(key)) {
                continue;
            }
            seen.add(key);
            // Самоссылки пайплайна («…по запросу "query"», повтор самого
            // запроса) — не уточнения, а шум генерации.
            if (query.length > 0
                && (key === query || key.includes(`"${query}"`) || key.includes(`«${query}»`))) {
                continue;
            }
            suggestions.push(text);
        }
        if (suggestions.length === 0) {
            return html``;
        }
        return html`
            <section class="suggest-panel">
                <p class="panel-label"><platform-icon name="search" size="14"></platform-icon><span>${this.t('search_page.related_label')}</span></p>
                <div class="suggest-list">
                    ${suggestions.map((text) => html`
                        <button class="suggest-chip" type="button" ?disabled=${this._preparingFiles} @click=${() => this._suggest(text)}>
                            <span>${text}</span>
                            <platform-icon name="chevron-right" size="16"></platform-icon>
                        </button>
                    `)}
                </div>
            </section>
        `;
    }

    _researchReportTemplate(stream: PublicSearchStream) {
        let out = markdownToHtml(stream.report);
        const sources = stream.research_sources;
        if (sources.length > 0) {
            out = applyInlineCitations(out, (index) => {
                if (!Number.isInteger(index) || index < 1) {
                    return null;
                }
                const match = sources.find((item) => item.index === index);
                if (match === undefined || !/^https?:\/\//.test(match.url)) {
                    return null;
                }
                return { url: match.url, label: match.title };
            });
        }
        return unsafeHTML(out);
    }

    _researchPhaseLabelKey(phase: string) {
        if (phase === 'plan') {
            return 'search_page.research_phase_plan';
        }
        if (phase === 'searching' || phase === 'search') {
            return 'search_page.research_phase_search';
        }
        if (phase === 'reading' || phase === 'read') {
            return 'search_page.research_phase_read';
        }
        if (phase === 'reflecting' || phase === 'reflect') {
            return 'search_page.research_phase_reflect';
        }
        if (phase === 'synthesizing') {
            return 'search_page.research_phase_synthesize';
        }
        return 'search_page.research_phase_start';
    }

    _renderResearchStep(step: PublicSearchResearchStep) {
        if (step.phase === 'plan') {
            return this.t('search_page.research_step_plan', { count: String(step.count) });
        }
        if (step.phase === 'search') {
            return this.t('search_page.research_step_search', { count: String(step.count) });
        }
        if (step.phase === 'read') {
            return this.t('search_page.research_step_read', { title: step.title });
        }
        if (step.phase === 'reflect') {
            return this.t('search_page.research_step_reflect', { count: String(step.count) });
        }
        return step.phase;
    }

    _renderResearchTimeline(stream: PublicSearchStream) {
        const steps = stream.research_steps;
        return html`
            <section class="answer-panel">
                <p class="panel-label">
                    ${stream.completed ? html`<platform-icon name="check" size="14"></platform-icon>` : html`<span class="stream-dot"></span>`}
                    <span>${this.t('search_page.research_timeline_label')}</span>
                </p>
                <div class="research-timeline">
                    ${steps.length === 0
                        ? html`<div class="research-step" data-active="true">
                            <platform-icon class="step-icon" name="sparkle" size="14"></platform-icon>
                            <span>${this.t(this._researchPhaseLabelKey(stream.phase))}</span>
                        </div>`
                        : repeat(
                            steps,
                            (step, index) => `${step.phase}-${index}-${step.count}`,
                            (step) => html`
                                <div class="research-step">
                                    <platform-icon class="step-icon" name="check" size="14"></platform-icon>
                                    <span>${this._renderResearchStep(step)}</span>
                                </div>
                            `,
                        )}
                    ${!stream.completed && steps.length > 0 ? html`
                        <div class="research-step" data-active="true">
                            <span class="stream-dot"></span>
                            <span>${this.t(this._researchPhaseLabelKey(stream.phase))}</span>
                        </div>
                    ` : nothing}
                </div>
            </section>
        `;
    }

    _researchReportPendingKey(stream: PublicSearchStream) {
        if (stream.phase === 'synthesizing') {
            return 'search_page.research_report_synthesizing';
        }
        if (stream.phase === 'plan') {
            return 'search_page.research_phase_plan';
        }
        if (stream.phase === 'searching' || stream.phase === 'search') {
            return 'search_page.research_phase_search';
        }
        if (stream.phase === 'reading' || stream.phase === 'read') {
            return 'search_page.research_phase_read';
        }
        if (stream.phase === 'reflecting' || stream.phase === 'reflect') {
            return 'search_page.research_phase_reflect';
        }
        return 'search_page.research_report_pending';
    }

    _renderResearchPlan(stream: PublicSearchStream) {
        const subQuestions = stream.research_sub_questions;
        const outline = stream.research_outline;
        if (subQuestions.length === 0 && outline.length === 0) {
            return nothing;
        }
        return html`
            ${subQuestions.length > 0 ? html`
                <section class="suggest-panel">
                    <p class="panel-label">
                        <platform-icon name="layers" size="14"></platform-icon>
                        <span>${this.t('search_page.research_subquestions_label')}</span>
                    </p>
                    <ul class="research-subquestions">
                        ${subQuestions.map((question: string) => html`<li>${question}</li>`)}
                    </ul>
                </section>
            ` : nothing}
            ${outline.length > 0 ? html`
                <section class="suggest-panel">
                    <p class="panel-label">
                        <platform-icon name="list" size="14"></platform-icon>
                        <span>${this.t('search_page.research_outline_label')}</span>
                    </p>
                    <ul class="research-subquestions">
                        ${outline.map((section: string) => html`<li>${section}</li>`)}
                    </ul>
                </section>
            ` : nothing}
        `;
    }

    _renderResearchReport(stream: PublicSearchStream) {
        const error = this._search.error;
        if (typeof error === 'string' && error !== '') {
            return this._renderSearchError();
        }
        const showReport = stream.completed || stream.phase === 'synthesizing';
        const hasReport = showReport && stream.report.trim() !== '';
        return html`
            <section class="answer-panel research-report">
                <p class="panel-label">
                    ${stream.completed ? html`<platform-icon name="sparkle" size="14"></platform-icon>` : html`<span class="stream-dot"></span>`}
                    <span>${this.t('search_page.research_report_label')}</span>
                </p>
                ${stream.research_brief !== '' ? html`<p class="research-brief">${stream.research_brief}</p>` : nothing}
                ${hasReport
                    ? html`<div class="answer-text" data-role="answer-text" @click=${this._onResearchReportClick}>${this._researchReportTemplate(stream)}</div>`
                    : html`<div class="answer-placeholder">${this.t(this._researchReportPendingKey(stream))}</div>`}
            </section>
        `;
    }

    _onResearchReportClick(event: Event) {
        const rank = this._citationRankFromEvent(event);
        if (rank === 0) {
            return;
        }
        const stream = this._searchStream();
        const match = stream.research_sources.find((item) => item.index === rank);
        if (match === undefined || match.url.length === 0) {
            return;
        }
        window.open(match.url, '_blank', 'noopener');
    }

    _renderResearchSources(stream: PublicSearchStream) {
        const sources = stream.research_sources;
        if (sources.length === 0 && !this._search.busy) {
            return nothing;
        }
        return html`
            <section class="sources-panel">
                <p class="panel-label">
                    <platform-icon name="link" size="14"></platform-icon>
                    <span>${this.t('search_page.sources_label')}</span>
                    <span class="panel-count">${sources.length}</span>
                </p>
                <div class="source-list">
                    ${sources.length === 0 && this._search.busy ? html`
                        ${this._renderSkeletons()}
                    ` : nothing}
                    ${repeat(
                        sources,
                        (source) => source.url,
                        (source) => html`
                            <article class="source-card">
                                <div class="source-body">
                                    <div class="source-head">
                                        <span class="source-rank">${source.index}</span>
                                        <a class="source-title" href=${source.url} target="_blank" rel="noopener">${source.title}</a>
                                    </div>
                                    <p class="source-snippet">${source.snippet !== '' ? this._renderSnippet(source.snippet) : source.url}</p>
                                </div>
                            </article>
                        `,
                    )}
                </div>
            </section>
        `;
    }

    _renderResearch(stream: PublicSearchStream) {
        return html`
            <main class="results-wrap">
                <div class="primary-column">
                    ${this._renderResearchReport(stream)}
                    ${this._renderResearchSources(stream)}
                </div>
                <aside class="side-column">
                    ${this._renderResearchTimeline(stream)}
                    ${this._renderResearchPlan(stream)}
                </aside>
            </main>
        `;
    }

    _renderBody(stream: PublicSearchStream) {
        const active = this._isStreamActive(stream);
        if (!active) {
            return html`<p class="search-hint">${this.t('search_page.empty_hint')}</p>`;
        }
        if (stream.mode === 'research') {
            return this._renderResearch(stream);
        }
        return html`
            <main class="results-wrap">
                <div class="primary-column">
                    ${stream.mode === 'deep' ? this._renderAnswer(stream) : nothing}
                    ${this._renderSources(stream)}
                </div>
                <aside class="side-column">
                    ${stream.mode === 'quick' ? this._renderAnswer(stream) : nothing}
                    ${this._renderSuggestions(stream)}
                    ${this._renderProviders(stream)}
                </aside>
            </main>
        `;
    }

    override render(): TemplateResult {
        const stream = this._searchStream();
        const active = this._isStreamActive(stream);
        return html`
            <landing-header></landing-header>
            <div class="marketing-page-container">
                <div class="page" data-entry=${this._entryAnimation}>
                    <section class=${active ? 'search-head is-active' : 'search-head'}>
                        ${active ? nothing : html`<h1 class="search-title">${this.t('search_page.title')}</h1>`}
                        ${this._renderComposer()}
                    </section>
                    ${this._renderBody(stream)}
                </div>
                <landing-footer></landing-footer>
            </div>
        `;
    }
}

customElements.define('public-search-page', PublicSearchPage);
