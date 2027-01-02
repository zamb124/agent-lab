/**
 * Публичный запуск Linnex Search.
 *
 * Исполнение остаётся в Flows A2A/SSE:
 *   1. frontend выдаёт short-lived embed-session token;
 *   2. узлы public_search передают поэтапные результаты в state (`serp_results`, `serp_completed`,
 *      `research_*`), которые приходят артефактом `state` (snapshot + RFC 6902 патчи),
 *      а текст ответа — артефактом `response`;
 *   3. эта фабрика сводит их в SERP-state для UI.
 */
import { instantMilliseconds } from '@platform/lib/utils/instant.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { createAsyncOp } from '@platform/lib/events/index.js';
import { httpRequest, HttpError } from '@platform/lib/events/http.js';
import { a2aEndpointUrl, buildSendMessageBody, buildSubscribeTaskBody, buildUserMessage, createProtocolId } from '@platform/lib/a2a/a2a-codec.js';
import {
    A2aEventLedger,
    A2aRejection,
    A2aTransportError,
    waitForA2aRetry,
    consumeA2AStream as consumeA2aStream,
    sameJson,
    isTerminalTaskState,
    unwrapA2aStreamResult,
} from '@platform/lib/a2a/a2a-stream.js';
import { RESPONSE_ARTIFACT_NAME, STATE_ARTIFACT_ID } from '@platform/lib/a2a/constants.js';
import { applyStateParts, textFromParts } from '@platform/lib/a2a/parts.js';
import type { EffectCtx, PlatformEvent } from '@platform/lib/events/contract.js';
import type { A2aUnwrappedFrame } from '@platform/lib/a2a/a2a-stream.js';
import {
    takePendingPublicSearchRunFiles,
    uploadPublicSearchFilesForA2a,
} from '../../_helpers/public-search-files.js';

import type { AsyncOpSlice } from '@platform/lib/events/factories/async-op.js';
import { isPublicSearchMode, type PublicSearchMode } from '../../_helpers/public-search-route.js';

const PUBLIC_SEARCH_ERROR_KINDS = Object.freeze(new Set([
    'search_timeout',
    'search_service_unavailable',
    'search_runtime_unavailable',
    'search_stream_incomplete',
    'search_check_result',
    'search_check_expired',
    'search_quota_exhausted',
    'search_failed',
]));
const PUBLIC_SEARCH_STREAM_EVENT = 'frontend/public_search_run/stream_event';
const PUBLIC_SEARCH_SOURCE_STREAM_EVENT = 'frontend/public_search_source_describe/stream_event';
const RUN_ID_PATTERN = /^[A-Za-z0-9_-]+$/;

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

interface ProviderStatus {
    ok: boolean;
    latency_ms: number;
    results_count: number;
    error: string | null;
    selected: boolean;
    skipped: boolean;
    skip_reason: string | null;
}

interface SearchSuggestion {
    text: string;
    kind: string;
    score: number;
}

interface ResultInsight {
    title: string;
    url: string;
    provider: string;
    rank: number;
    confidence: number;
    matched_terms: string[];
    relevance_hint: string;
    actions: string[];
}

interface ResearchStep {
    phase: string;
    count: number;
    title: string;
}

interface ResearchSource {
    index: number;
    url: string;
    title: string;
    provider: string;
    site_name: string;
    snippet: string;
}

interface PublicSearchStream extends SearchAllowance {
    kind: 'public_search_stream';
    version: 1;
    run_id: string;
    query: string;
    mode: PublicSearchMode;
    phase: string;
    activity: string;
    task_id: string;
    context_id: string;
    task_primed: boolean;
    results: PublicSearchResult[];
    providers: Record<string, ProviderStatus>;
    suggestions: SearchSuggestion[];
    followups: SearchSuggestion[];
    result_insights: ResultInsight[];
    answer: string;
    effective_query: string;
    markdown_sources: string;
    completed: boolean;
    serp_cache_key: string;
    rank_stage: 'preview' | 'refined';
    total_count: number;
    has_more: boolean;
    results_offset: number;
    page_limit: number;
    research_brief: string;
    research_sub_questions: string[];
    research_outline: string[];
    research_steps: ResearchStep[];
    research_sources: ResearchSource[];
    report: string;
}

interface SourceDescribeStream {
    kind: 'public_search_source_stream';
    version: 1;
    run_id: string;
    query: string;
    title: string;
    url: string;
    display_url: string;
    provider: string;
    rank: number;
    phase: string;
    activity: string;
    task_id: string;
    context_id: string;
    task_primed: boolean;
    answer: string;
    completed: boolean;
}

interface SearchAllowance {
    remaining_units: number | null;
    research_units: number | null;
}

function _searchAllowance(value: Record<string, unknown>): SearchAllowance {
    if (value.remaining_units == null) return { remaining_units: null, research_units: null };
    const remaining = _requireNumber(value.remaining_units, 'remaining_units');
    const cost = _requireNumber(value.research_units, 'research_units');
    if (!Number.isSafeInteger(remaining) || remaining < 0 || !Number.isSafeInteger(cost) || cost < 1) {
        throw new Error('Invalid public search allowance');
    }
    return { remaining_units: remaining, research_units: cost };
}

interface PublicSearchSession extends SearchAllowance {
    token: string;
    token_type: string;
    expires_at: string;
    embed_id: string;
    flow_id: string;
    branch_id: string;
}

interface SearchRunRequest {
    parents: string[];
    history: { question: string; answer: string }[];
    language: string;
    cacheKey: string;
    run_id: string;
    query: string;
    mode: PublicSearchMode;
}

type SearchCommand = SearchRunRequest | { run_id: string; check: true };

interface SourceDescribeRequest {
    run_id: string;
    query: string;
    mode: 'source';
    source: PublicSearchResult;
}

interface StagedSearchEvent {
    type: string;
    payload: unknown;
}

interface TaskStreamFields {
    completed: boolean;
    task_id: string;
    context_id: string;
    task_primed: boolean;
}

let activeSearchRun: { run_id: string; controller: AbortController } | null = null;

/** @type {Map<string, ReturnType<typeof _normalizeSession>>} */
const publicSearchSessionByMode = new Map<string, PublicSearchSession>();

const PUBLIC_SEARCH_SESSION_EXPIRY_SKEW_MS = 30_000;

function _emptyStream(): PublicSearchStream {
    return {
        kind: 'public_search_stream',
        version: 1,
        run_id: '',
        query: '',
        mode: 'quick',
        phase: 'idle',
        activity: '',
        task_id: '',
        context_id: '',
        task_primed: false,
        results: [],
        providers: {},
        suggestions: [],
        followups: [],
        result_insights: [],
        answer: '',
        effective_query: '',
        markdown_sources: '',
        completed: false,
        serp_cache_key: '',
        rank_stage: 'preview',
        total_count: 0,
        has_more: false,
        remaining_units: null,
        research_units: null,
        results_offset: 0,
        page_limit: 10,
        research_brief: '',
        research_sub_questions: [],
        research_outline: [],
        research_steps: [],
        research_sources: [],
        report: '',
    };
}

function _emptySourceDescribeStream(): SourceDescribeStream {
    return {
        kind: 'public_search_source_stream',
        version: 1,
        run_id: '',
        query: '',
        title: '',
        url: '',
        display_url: '',
        provider: '',
        rank: 0,
        phase: 'idle',
        activity: '',
        task_id: '',
        context_id: '',
        task_primed: false,
        answer: '',
        completed: false,
    };
}

function _requireObject(value: unknown, label: string): Record<string, unknown> {
    if (!isPlainRecord(value)) {
        throw new Error(`${label} must be an object`);
    }
    return value;
}

function _requireArray(value: unknown, label: string) {
    if (!Array.isArray(value)) {
        throw new Error(`${label} must be an array`);
    }
    return value;
}

function _requireString(value: unknown, label: string) {
    if (typeof value !== 'string') {
        throw new Error(`${label} must be a string`);
    }
    return value;
}

function _requireNonEmptyString(value: unknown, label: string) {
    const text = _requireString(value, label).trim();
    if (text === '') {
        throw new Error(`${label} must be non-empty`);
    }
    return text;
}

function _requireNumber(value: unknown, label: string) {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
        throw new Error(`${label} must be a finite number`);
    }
    return value;
}

function _requireBoolean(value: unknown, label: string) {
    if (value !== true && value !== false) {
        throw new Error(`${label} must be boolean`);
    }
    return value;
}

function _requireNullableString(value: unknown, label: string) {
    if (value === null) {
        return null;
    }
    return _requireString(value, label);
}

function _requireRankStage(value: unknown, label: string) {
    const stage = _requireNonEmptyString(value, label);
    if (stage !== 'preview' && stage !== 'refined') {
        throw new Error(`${label} is invalid`);
    }
    return stage;
}

function _requireSearchRunMode(value: unknown, label: string) {
    const mode = _requireNonEmptyString(value, label);
    if (!isPublicSearchMode(mode)) {
        throw new Error(`${label} is invalid`);
    }
    return mode;
}

function _requirePublicSearchSessionMode(value: unknown, label: string) {
    const mode = _requireNonEmptyString(value, label);
    if (mode !== 'source' && !isPublicSearchMode(mode)) {
        throw new Error(`${label} is invalid`);
    }
    return mode;
}

function _requirePublicSearchErrorKind(value: unknown, label: string) {
    const kind = _requireNonEmptyString(value, label);
    if (!PUBLIC_SEARCH_ERROR_KINDS.has(kind)) {
        throw new Error(`${label} is invalid`);
    }
    return kind;
}

function _normalizeRunPayload(payload: unknown): SearchCommand {
    const body = _requireObject(payload, 'frontend/public_search_run payload');
    const runId = _requireNonEmptyString(body.run_id, 'run_id');
    if (!RUN_ID_PATTERN.test(runId)) {
        throw new Error('run_id must contain only latin letters, digits, underscore or dash');
    }
    if ('check' in body) {
        if (body.check !== true) throw new Error('check must be true');
        return { run_id: runId, check: true };
    }
    const query = _requireNonEmptyString(body.query, 'query');
    const mode = _requireSearchRunMode(body.mode, 'mode');
    if (Object.prototype.hasOwnProperty.call(body, 'files')) {
        throw new Error(
            'frontend/public_search_run: files payload removed; use pending browser Files + chunked upload',
        );
    }
    const history = _requireArray(body.history, 'history').map((entry) => {
        const item = _requireObject(entry, 'history item');
        return { question: _requireNonEmptyString(item.question, 'question'), answer: _requireString(item.answer, 'answer') };
    });
    const language = _requireNonEmptyString(body.language, 'language');
    const cacheKey = _requireString(body.cacheKey, 'cacheKey');
    const parents = _normalizeStringArray(body.parents, 'parents');
    if (parents.length !== history.length) throw new Error('Search history must match the parent routes');
    return { run_id: runId, query, mode, history, language, cacheKey, parents };
}

function _normalizeResult(value: unknown, index: number) {
    const item = _requireObject(value, `results[${index}]`);
    return {
        title: _requireNonEmptyString(item.title, `results[${index}].title`),
        url: _requireNonEmptyString(item.url, `results[${index}].url`),
        snippet: _requireString(item.snippet, `results[${index}].snippet`),
        display_url: _requireString(item.display_url, `results[${index}].display_url`),
        provider: _requireNonEmptyString(item.provider, `results[${index}].provider`),
        provider_rank: _requireNumber(item.provider_rank, `results[${index}].provider_rank`),
        rank: _requireNumber(item.rank, `results[${index}].rank`),
        score: _requireNumber(item.score, `results[${index}].score`),
        published_at: _requireNullableString(item.published_at, `results[${index}].published_at`),
        source_type: _requireNonEmptyString(item.source_type, `results[${index}].source_type`),
        site_name: _requireString(item.site_name, `results[${index}].site_name`),
        favicon_url: _requireString(item.favicon_url, `results[${index}].favicon_url`),
        preview_image_url: _requireString(item.preview_image_url, `results[${index}].preview_image_url`),
    };
}

function _normalizeResults(value: unknown) {
    return _requireArray(value, 'results').map((item, index) => _normalizeResult(item, index));
}

function _normalizeProviders(value: unknown) {
    const providers = _requireObject(value, 'providers');
    const out: Record<string, ProviderStatus> = {};
    for (const [name, raw] of Object.entries(providers)) {
        const status = _requireObject(raw, `providers.${name}`);
        out[name] = {
            ok: _requireBoolean(status.ok, `providers.${name}.ok`),
            latency_ms: _requireNumber(status.latency_ms, `providers.${name}.latency_ms`),
            results_count: _requireNumber(status.results_count, `providers.${name}.results_count`),
            error: _requireNullableString(status.error, `providers.${name}.error`),
            selected: _requireBoolean(status.selected, `providers.${name}.selected`),
            skipped: _requireBoolean(status.skipped, `providers.${name}.skipped`),
            skip_reason: _requireNullableString(status.skip_reason, `providers.${name}.skip_reason`),
        };
    }
    return out;
}

function _normalizeSuggestion(value: unknown, index: number, label: string) {
    const item = _requireObject(value, `${label}[${index}]`);
    return {
        text: _requireNonEmptyString(item.text, `${label}[${index}].text`),
        kind: _requireNonEmptyString(item.kind, `${label}[${index}].kind`),
        score: _requireNumber(item.score, `${label}[${index}].score`),
    };
}

function _normalizeSuggestions(value: unknown, label: string) {
    return _requireArray(value, label).map((item, index) => _normalizeSuggestion(item, index, label));
}

function _normalizeStringArray(value: unknown, label: string) {
    return _requireArray(value, label).map((item, index) => _requireString(item, `${label}[${index}]`));
}

function _normalizeInsight(value: unknown, index: number) {
    const item = _requireObject(value, `result_insights[${index}]`);
    return {
        title: _requireNonEmptyString(item.title, `result_insights[${index}].title`),
        url: _requireNonEmptyString(item.url, `result_insights[${index}].url`),
        provider: _requireNonEmptyString(item.provider, `result_insights[${index}].provider`),
        rank: _requireNumber(item.rank, `result_insights[${index}].rank`),
        confidence: _requireNumber(item.confidence, `result_insights[${index}].confidence`),
        matched_terms: _normalizeStringArray(item.matched_terms, `result_insights[${index}].matched_terms`),
        relevance_hint: _requireNonEmptyString(item.relevance_hint, `result_insights[${index}].relevance_hint`),
        actions: _normalizeStringArray(item.actions, `result_insights[${index}].actions`),
    };
}

function _normalizeInsights(value: unknown) {
    return _requireArray(value, 'result_insights').map((item, index) => _normalizeInsight(item, index));
}

function _normalizeResearchStep(value: unknown, index: number) {
    const item = _requireObject(value, `research_steps[${index}]`);
    return {
        phase: _requireNonEmptyString(item.phase, `research_steps[${index}].phase`),
        count: _requireNumber(item.count, `research_steps[${index}].count`),
        title: _requireString(item.title, `research_steps[${index}].title`),
    };
}

function _normalizeResearchSteps(value: unknown) {
    return _requireArray(value, 'research_steps').map((item, index) => _normalizeResearchStep(item, index));
}

function _normalizeResearchSource(value: unknown, index: number) {
    const item = _requireObject(value, `research_sources[${index}]`);
    return {
        index: _requireNumber(item.index, `research_sources[${index}].index`),
        url: _requireNonEmptyString(item.url, `research_sources[${index}].url`),
        title: _requireNonEmptyString(item.title, `research_sources[${index}].title`),
        provider: _requireString(item.provider, `research_sources[${index}].provider`),
        site_name: _requireString(item.site_name, `research_sources[${index}].site_name`),
        snippet: _requireString(item.snippet, `research_sources[${index}].snippet`),
    };
}

function _normalizeResearchSources(value: unknown) {
    return _requireArray(value, 'research_sources').map((item, index) => _normalizeResearchSource(item, index));
}

function _normalizeFailedRunPayload(event: PlatformEvent) {
    const payload = _requireObject(event.payload, 'failed payload');
    const body = _requireObject(payload.body, 'failed payload body');
    return {
        run_id: _requireNonEmptyString(body.run_id, 'failed payload body.run_id'),
        error_kind: _requirePublicSearchErrorKind(body.error_kind, 'failed payload body.error_kind'),
        detail: _requireString(body.detail, 'failed payload body.detail'),
    };
}

function _normalizeSourceDescribePayload(payload: unknown): SourceDescribeRequest {
    const body = _requireObject(payload, 'frontend/public_search_source_describe payload');
    const runId = _requireNonEmptyString(body.run_id, 'run_id');
    if (!RUN_ID_PATTERN.test(runId)) {
        throw new Error('run_id must contain only latin letters, digits, underscore or dash');
    }
    const query = _requireNonEmptyString(body.query, 'query');
    const source = _normalizeResult(body.source, 0);
    return { run_id: runId, query, mode: 'source', source };
}

function _contextIdFromRunId(runId: unknown) {
    const value = _requireNonEmptyString(runId, 'run_id');
    if (!RUN_ID_PATTERN.test(value)) {
        throw new Error('run_id must contain only latin letters, digits, underscore or dash');
    }
    return value;
}

function _streamFromRunPayload(payload: SearchRunRequest): PublicSearchStream {
    return {
        ..._emptyStream(),
        run_id: payload.run_id,
        query: payload.query,
        mode: payload.mode,
        context_id: _contextIdFromRunId(payload.run_id),
        phase: 'starting',
    };
}

function _sourceStreamFromPayload(payload: SourceDescribeRequest): SourceDescribeStream {
    return {
        ..._emptySourceDescribeStream(),
        run_id: payload.run_id,
        query: payload.query,
        title: payload.source.title,
        url: payload.source.url,
        display_url: payload.source.display_url,
        provider: payload.source.provider,
        rank: payload.source.rank,
        context_id: _contextIdFromRunId(payload.run_id),
        phase: 'starting',
    };
}

function _normalizeStreamPayload(value: unknown): PublicSearchStream {
    const stream = _requireObject(value, 'stream');
    return {
        kind: 'public_search_stream',
        version: 1,
        run_id: _requireNonEmptyString(stream.run_id, 'stream.run_id'),
        query: _requireNonEmptyString(stream.query, 'stream.query'),
        mode: _requireSearchRunMode(stream.mode, 'stream.mode'),
        phase: _requireNonEmptyString(stream.phase, 'stream.phase'),
        activity: _requireString(stream.activity, 'stream.activity'),
        task_id: _requireString(stream.task_id, 'stream.task_id'),
        context_id: _requireString(stream.context_id, 'stream.context_id'),
        task_primed: _requireBoolean(stream.task_primed, 'stream.task_primed'),
        results: _normalizeResults(stream.results),
        providers: _normalizeProviders(stream.providers),
        suggestions: _normalizeSuggestions(stream.suggestions, 'suggestions'),
        followups: _normalizeSuggestions(stream.followups, 'followups'),
        result_insights: _normalizeInsights(stream.result_insights),
        answer: _requireString(stream.answer, 'stream.answer'),
        effective_query: _requireString(stream.effective_query, 'stream.effective_query'),
        markdown_sources: _requireString(stream.markdown_sources, 'stream.markdown_sources'),
        completed: _requireBoolean(stream.completed, 'stream.completed'),
        serp_cache_key: _requireString(stream.serp_cache_key, 'stream.serp_cache_key'),
        rank_stage: _requireRankStage(stream.rank_stage, 'stream.rank_stage'),
        total_count: _requireNumber(stream.total_count, 'stream.total_count'),
        has_more: _requireBoolean(stream.has_more, 'stream.has_more'),
        ..._searchAllowance(stream),
        results_offset: _requireNumber(stream.results_offset, 'stream.results_offset'),
        page_limit: _requireNumber(stream.page_limit, 'stream.page_limit'),
        research_brief: _requireString(stream.research_brief, 'stream.research_brief'),
        research_sub_questions: _normalizeStringArray(stream.research_sub_questions, 'stream.research_sub_questions'),
        research_outline: _normalizeStringArray(stream.research_outline, 'stream.research_outline'),
        research_steps: _normalizeResearchSteps(stream.research_steps),
        research_sources: _normalizeResearchSources(stream.research_sources),
        report: _requireString(stream.report, 'stream.report'),
    };
}

function _normalizeSourceDescribeStream(value: unknown): SourceDescribeStream {
    const stream = _requireObject(value, 'source_stream');
    return {
        kind: 'public_search_source_stream',
        version: 1,
        run_id: _requireNonEmptyString(stream.run_id, 'source_stream.run_id'),
        query: _requireNonEmptyString(stream.query, 'source_stream.query'),
        title: _requireNonEmptyString(stream.title, 'source_stream.title'),
        url: _requireNonEmptyString(stream.url, 'source_stream.url'),
        display_url: _requireString(stream.display_url, 'source_stream.display_url'),
        provider: _requireNonEmptyString(stream.provider, 'source_stream.provider'),
        rank: _requireNumber(stream.rank, 'source_stream.rank'),
        phase: _requireNonEmptyString(stream.phase, 'source_stream.phase'),
        activity: _requireString(stream.activity, 'source_stream.activity'),
        task_id: _requireString(stream.task_id, 'source_stream.task_id'),
        context_id: _requireString(stream.context_id, 'source_stream.context_id'),
        task_primed: _requireBoolean(stream.task_primed, 'source_stream.task_primed'),
        answer: _requireString(stream.answer, 'source_stream.answer'),
        completed: _requireBoolean(stream.completed, 'source_stream.completed'),
    };
}

function _normalizeSession(value: unknown): PublicSearchSession {
    const session = _requireObject(value, 'public search session');
    const tokenType = _requireNonEmptyString(session.token_type, 'session.token_type');
    if (tokenType !== 'Bearer') {
        throw new Error('session.token_type must be Bearer');
    }
    return {
        ..._searchAllowance(session),
        token: _requireNonEmptyString(session.token, 'session.token'),
        token_type: tokenType,
        expires_at: _requireNonEmptyString(session.expires_at, 'session.expires_at'),
        embed_id: _requireNonEmptyString(session.embed_id, 'session.embed_id'),
        flow_id: _requireNonEmptyString(session.flow_id, 'session.flow_id'),
        branch_id: _requirePublicSearchSessionMode(session.branch_id, 'session.branch_id'),
    };
}

function _windowOrigin() {
    if (typeof window === 'undefined' || !window.location || typeof window.location.origin !== 'string') {
        throw new Error('window.location.origin required for public search');
    }
    return window.location.origin;
}

function _flowsBaseUrl() {
    return `${_windowOrigin()}/flows`;
}

function _publishStream(ctx: EffectCtx, eventId: string, stream: PublicSearchStream) {
    ctx.dispatch(
        PUBLIC_SEARCH_STREAM_EVENT,
        { stream: { ...stream } },
        { causation_id: eventId, source: 'http' },
    );
}

/** First text and state transitions are immediate. Publish at most once per frame between them. */
function _createStreamPublisher(
    ctx: EffectCtx, eventId: string, stream: PublicSearchStream,
) {
    let frame: number | null = null;
    const cancel = () => {
        if (frame !== null) cancelAnimationFrame(frame);
        frame = null;
    };
    const flush = () => {
        cancel();
        _publishStream(ctx, eventId, stream);
    };
    return {
        publish(immediate: boolean) {
            if (immediate) flush();
            else frame ??= requestAnimationFrame(flush);
        },
        cancel,
    };
}

function _publishSourceDescribeStream(ctx: EffectCtx, eventId: string, sourceStream: SourceDescribeStream) {
    ctx.dispatch(
        PUBLIC_SEARCH_SOURCE_STREAM_EVENT,
        { source_stream: _normalizeSourceDescribeStream(sourceStream) },
        { causation_id: eventId, source: 'http' },
    );
}

function _replaceActiveSearchRun(runId: string, controller: AbortController) {
    const id = _requireNonEmptyString(runId, 'active search run_id');
    if (!(controller instanceof AbortController)) {
        throw new Error('active search controller must be AbortController');
    }
    if (activeSearchRun !== null) {
        activeSearchRun.controller.abort();
    }
    activeSearchRun = { run_id: id, controller };
}

function _clearActiveSearchRun(runId: string, controller: AbortController) {
    const id = _requireNonEmptyString(runId, 'active search run_id');
    if (!(controller instanceof AbortController)) {
        throw new Error('active search controller must be AbortController');
    }
    if (
        activeSearchRun !== null
        && activeSearchRun.run_id === id
        && activeSearchRun.controller === controller
    ) {
        activeSearchRun = null;
    }
}

function _applySearchUiEvent(stream: PublicSearchStream, event: StagedSearchEvent) {
    const eventType = _requireNonEmptyString(event.type, 'staged search event type');
    if (eventType.startsWith('files.')) {
        return;
    }
    const payload = _requireObject(event.payload, 'staged search event payload');
    if (eventType === 'search/serp/results_ready') {
        stream.phase = 'results';
        stream.rank_stage = 'preview';
        stream.results = _normalizeResults(payload.results);
        stream.providers = _normalizeProviders(payload.providers);
        stream.total_count = _requireNumber(payload.total_count, 'results_ready.total_count');
        stream.has_more = _requireBoolean(payload.has_more, 'results_ready.has_more');
        stream.results_offset = stream.results.length;
        if (Object.prototype.hasOwnProperty.call(payload, 'serp_cache_key')) {
            const cacheKey = payload.serp_cache_key;
            if (cacheKey === null) {
                stream.serp_cache_key = '';
            } else {
                stream.serp_cache_key = _requireNonEmptyString(cacheKey, 'results_ready.serp_cache_key');
            }
        }
        if (Object.prototype.hasOwnProperty.call(payload, 'limit')) {
            stream.page_limit = _requireNumber(payload.limit, 'results_ready.limit');
        }
        return;
    }
    if (eventType === 'search/serp/results_refined') {
        stream.rank_stage = 'refined';
        stream.results = _normalizeResults(payload.results);
        stream.results_offset = stream.results.length;
        if (Object.prototype.hasOwnProperty.call(payload, 'serp_cache_key')) {
            const cacheKey = payload.serp_cache_key;
            if (cacheKey === null) {
                stream.serp_cache_key = '';
            } else {
                stream.serp_cache_key = _requireNonEmptyString(cacheKey, 'results_refined.serp_cache_key');
            }
        }
        return;
    }
    if (eventType === 'search/serp/suggestions_ready') {
        stream.phase = 'suggestions';
        stream.suggestions = _normalizeSuggestions(payload.suggestions, 'suggestions');
        stream.followups = _normalizeSuggestions(payload.followups, 'followups');
        return;
    }
    if (eventType === 'search/serp/insights_ready') {
        stream.phase = 'insights';
        stream.result_insights = _normalizeInsights(payload.result_insights);
        return;
    }
    if (eventType === 'search/research/plan_ready') {
        stream.phase = 'plan';
        stream.report = '';
        stream.query = _requireNonEmptyString(payload.query, 'plan_ready.query');
        stream.research_brief = _requireString(payload.brief, 'plan_ready.brief');
        stream.research_sub_questions = _normalizeStringArray(payload.sub_questions, 'plan_ready.sub_questions');
        stream.research_outline = _normalizeStringArray(payload.outline, 'plan_ready.outline');
        const plannedQueries = _normalizeStringArray(payload.queries, 'plan_ready.queries');
        stream.research_steps = [...stream.research_steps, { phase: 'plan', count: plannedQueries.length, title: '' }];
        return;
    }
    if (eventType === 'search/research/search_ready') {
        stream.phase = 'searching';
        const found = _requireNumber(payload.found, 'search_ready.found');
        stream.research_steps = [...stream.research_steps, { phase: 'search', count: found, title: '' }];
        return;
    }
    if (eventType === 'search/research/source_read') {
        stream.phase = 'reading';
        const sourceIndex = _requireNumber(payload.index, 'source_read.index');
        const sourceTitle = _requireNonEmptyString(payload.title, 'source_read.title');
        const sourceUrl = _requireNonEmptyString(payload.url, 'source_read.url');
        const sourceProvider = _requireString(payload.provider, 'source_read.provider');
        const sourceSiteName = _requireString(payload.site_name, 'source_read.site_name');
        if (!stream.research_sources.some((item) => item.index === sourceIndex)) {
            stream.research_sources = [...stream.research_sources, {
                index: sourceIndex,
                url: sourceUrl,
                title: sourceTitle,
                provider: sourceProvider,
                site_name: sourceSiteName,
                snippet: '',
            }];
        }
        stream.research_steps = [...stream.research_steps, { phase: 'read', count: sourceIndex, title: sourceTitle }];
        return;
    }
    if (eventType === 'search/research/reflection_ready') {
        const needMore = _requireBoolean(payload.need_more, 'reflection_ready.need_more');
        stream.phase = needMore ? 'reflecting' : 'synthesizing';
        if (needMore === false) {
            stream.report = '';
        }
        const iteration = _requireNumber(payload.iteration, 'reflection_ready.iteration');
        stream.research_steps = [...stream.research_steps, { phase: 'reflect', count: iteration, title: '' }];
        return;
    }
    if (eventType === 'search/serp/completed' && payload.kind === 'public_search_research_report') {
        stream.phase = 'completed';
        stream.mode = 'research';
        stream.query = _requireNonEmptyString(payload.query, 'research_completed.query');
        stream.research_brief = _requireString(payload.brief, 'research_completed.brief');
        stream.research_outline = _normalizeStringArray(payload.outline, 'research_completed.outline');
        stream.research_sub_questions = _normalizeStringArray(payload.sub_questions, 'research_completed.sub_questions');
        stream.report = _requireNonEmptyString(payload.report, 'research_completed.report');
        stream.research_sources = _normalizeResearchSources(payload.sources);
        stream.completed = true;
        return;
    }
    if (eventType === 'search/serp/completed') {
        stream.phase = 'completed';
        stream.mode = _requireSearchRunMode(payload.mode, 'completed.mode');
        stream.query = _requireNonEmptyString(payload.query, 'completed.query');
        stream.answer = _requireNonEmptyString(payload.answer, 'completed.answer');
        stream.effective_query = payload.file_context === ''
            ? _requireNonEmptyString(payload.effective_query, 'completed.effective_query') : '';
        stream.markdown_sources = _requireNonEmptyString(payload.markdown_sources, 'completed.markdown_sources');
        stream.results = _normalizeResults(payload.results);
        stream.results_offset = stream.results.length;
        stream.providers = _normalizeProviders(payload.providers);
        stream.suggestions = _normalizeSuggestions(payload.suggestions, 'suggestions');
        stream.followups = _normalizeSuggestions(payload.followups, 'followups');
        stream.result_insights = _normalizeInsights(payload.result_insights);
        stream.completed = true;
        return;
    }
    throw new Error(`Unsupported public search staged event: ${eventType}`);
}

/** Пути state публичного поиска → staged-события SERP; порядок задаёт приоритет применения. */
const SEARCH_STATE_EVENTS: ReadonlyArray<readonly [string, string]> = Object.freeze([
    ['serp_results', 'search/serp/results_ready'],
    ['serp_results_refined', 'search/serp/results_refined'],
    ['serp_suggestions', 'search/serp/suggestions_ready'],
    ['serp_insights', 'search/serp/insights_ready'],
    ['research_plan', 'search/research/plan_ready'],
    ['research_search', 'search/research/search_ready'],
    ['research_reflection', 'search/research/reflection_ready'],
    ['serp_completed', 'search/serp/completed'],
]);

interface SearchStateFold {
    state: Record<string, unknown>;
    seen: Map<string, object>;
    sourcesRead: number;
}

function _createStateFold(): SearchStateFold {
    return { state: {}, seen: new Map(), sourcesRead: 0 };
}

function _stagedSearchEvents(fold: SearchStateFold) {
    const events: StagedSearchEvent[] = [];
    for (const [path, eventType] of SEARCH_STATE_EVENTS) {
        const payload = fold.state[path as string];
        if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
            fold.seen.delete(path);
            continue;
        }
        const previous = fold.seen.get(path);
        fold.seen.set(path, payload);
        if (sameJson(previous, payload)) continue;
        events.push({ type: eventType, payload });
    }
    const sourcesRead = fold.state.research_sources_read;
    if (Array.isArray(sourcesRead)) {
        for (const source of sourcesRead.slice(fold.sourcesRead)) {
            events.push({ type: 'search/research/source_read', payload: _requireObject(source, 'research_sources_read[]') });
        }
        fold.sourcesRead = sourcesRead.length;
    }
    return events;
}

function _createSearchTask(session: PublicSearchSession) {
    return { session, taskId: createProtocolId('search'), ledger: new A2aEventLedger() };
}

interface SearchRead {
    task: ReturnType<typeof _createSearchTask>;
    stream: PublicSearchStream;
    fold: SearchStateFold;
}

// A continuation never holds a submission or browser files. Keep credentials off the event bus.
let pendingRead: SearchRead | null = null;

function _unavailableSearchRead() {
    return new HttpError('search_check_expired', 410, { error_code: 'search_check_expired' });
}

/** Send once. A missing submission can only subscribe to the original task. */
async function _followSearch(
    { session, taskId, ledger }: ReturnType<typeof _createSearchTask>, stream: TaskStreamFields, signal: AbortSignal,
    consume: (frame: A2aUnwrappedFrame) => void,
    message?: Parameters<typeof buildUserMessage>[0], variables: Record<string, unknown> | null = null,
) {
    const url = a2aEndpointUrl({ baseUrl: _flowsBaseUrl(), embedId: session.embed_id });
    const headers = { Authorization: `${session.token_type} ${session.token}` };
    const submission = message && buildSendMessageBody(
        buildUserMessage({ ...message, taskId, contextId: stream.context_id }),
        { branchId: session.branch_id, variables },
    );
    let terminal = false;
    const onFrame = (frame: unknown) => {
        signal.throwIfAborted();
        const envelope = _requireObject(frame, 'A2A SSE frame');
        if ('error' in envelope) {
            const error = envelope.error;
            throw new Error(isPlainRecord(error) && typeof error.message === 'string' ? error.message : 'A2A stream error');
        }
        const unwrapped = unwrapA2aStreamResult(envelope.result);
        if (!unwrapped) throw new Error('Invalid A2A search frame');
        const { frameKind, event } = unwrapped;
        const id = frameKind === 'task' ? event.id : event.taskId;
        if (id !== taskId || event.contextId !== stream.context_id) throw new Error('Unexpected search task');
        if (isPlainRecord(event.status)) terminal = isTerminalTaskState(event.status.state);
        ledger.apply(unwrapped, consume);
    };
    const retries = submission ? 2 : 0;
    for (let attempt = 0; attempt <= retries; attempt++) {
        signal.throwIfAborted();
        if (attempt) await waitForA2aRetry(400 * attempt, signal);
        const body = attempt === 0 && submission ? submission : buildSubscribeTaskBody(taskId);
        try {
            await consumeA2aStream({ url, body, headers, credentials: 'omit', signal }, onFrame);
        } catch (error) {
            // An upstream timeout can occur after acceptance. Only read the same task.
            if (error instanceof A2aRejection && body !== submission) throw _unavailableSearchRead();
            const status = error instanceof Error && 'status' in error ? error.status : null;
            if (!(error instanceof A2aTransportError) && !(typeof status === 'number' && (status === 408 || status >= 500))) {
                throw error;
            }
        }
        signal.throwIfAborted();
        if (stream.completed || terminal) return true;
    }
    return false;
}

function _taskFrame(stream: TaskStreamFields, { frameKind, event }: A2aUnwrappedFrame) {
    if (stream.task_primed) return false;
    stream.task_id = _requireNonEmptyString(frameKind === 'task' ? event.id : event.taskId, 'task id');
    stream.task_primed = true;
    return true;
}

function _taskArtifacts(event: Record<string, unknown>) {
    return (Array.isArray(event.artifacts) ? event.artifacts : []).map(value => _requireObject(value, 'task.artifact'));
}

function _statusFrameError(status: Record<string, unknown>) {
    const state = _requireNonEmptyString(status.state, 'status.state');
    if (state === 'TASK_STATE_COMPLETED' || !isTerminalTaskState(state)) {
        return null;
    }
    const message = status.message;
    const text = isPlainRecord(message) ? textFromParts(message.parts) : '';
    return new Error(text !== '' ? text : `A2A task ${state}`);
}

/**
 * Один кадр SendStreamingMessage → SERP-stream. Возвращает true, когда кадр
 * требует немедленной публикации (staged-событие, старт Task), false для текстовых чанков.
 */
function _applySearchFrame(stream: PublicSearchStream, fold: SearchStateFold, unwrapped: A2aUnwrappedFrame) {
    const started = _taskFrame(stream, unwrapped);
    if (started && stream.phase === 'starting') {
        stream.phase = 'searching';
    }
    if (unwrapped.frameKind === 'task') {
        const error = _statusFrameError(_requireObject(unwrapped.event.status, 'task.status'));
        if (error) throw error;
        const artifacts = _taskArtifacts(unwrapped.event);
        const snapshot = artifacts.find(item => item.artifactId === STATE_ARTIFACT_ID);
        if (snapshot) {
            fold.state = applyStateParts({}, snapshot.parts);
            for (const stage of _stagedSearchEvents(fold)) _applySearchUiEvent(stream, stage);
        }
        const response = artifacts.find(item => item.name === RESPONSE_ARTIFACT_NAME);
        if (!stream.completed && response) {
            if (stream.phase === 'synthesizing') stream.report = textFromParts(response.parts);
            if (stream.phase === 'insights' || stream.phase === 'answering') stream.answer = textFromParts(response.parts);
        }
        return true;
    }
    if (unwrapped.frameKind === 'statusUpdate') {
        const status = _requireObject(unwrapped.event.status, 'statusUpdate.status');
        const error = _statusFrameError(status);
        if (error) throw error;
        const message = status.message;
        if (!isTerminalTaskState(status.state) && isPlainRecord(message)) {
            const activity = textFromParts(message.parts);
            if (activity !== '') {
                stream.activity = activity;
                return false;
            }
        }
        return true;
    }
    if (unwrapped.frameKind !== 'artifactUpdate') {
        return started;
    }
    const artifact = _requireObject(unwrapped.event.artifact, 'artifactUpdate.artifact');
    if (artifact.artifactId === STATE_ARTIFACT_ID) {
        fold.state = applyStateParts(fold.state, artifact.parts);
        const staged = _stagedSearchEvents(fold);
        for (const stagedEvent of staged) {
            _applySearchUiEvent(stream, stagedEvent);
        }
        return staged.length > 0 || started;
    }
    if (artifact.name === RESPONSE_ARTIFACT_NAME) {
        const chunk = textFromParts(artifact.parts);
        if (chunk === '') {
            return started;
        }
        if (stream.mode === 'research') {
            if (stream.phase === 'synthesizing') {
                stream.report = `${stream.report}${chunk}`;
            }
        } else if (stream.phase === 'insights' || stream.phase === 'answering') {
            stream.answer += chunk;
            stream.phase = 'answering';
        }
        return false;
    }
    return started;
}

function _applySourceDescribeFrame(stream: SourceDescribeStream, unwrapped: A2aUnwrappedFrame) {
    const started = _taskFrame(stream, unwrapped);
    if (started && stream.phase === 'starting') {
        stream.phase = 'reading';
    }
    if (unwrapped.frameKind === 'task') {
        const response = _taskArtifacts(unwrapped.event).find(item => item.name === RESPONSE_ARTIFACT_NAME);
        if (response) stream.answer = textFromParts(response.parts);
    }
    if (unwrapped.frameKind === 'statusUpdate' || unwrapped.frameKind === 'task') {
        const status = _requireObject(unwrapped.event.status, 'statusUpdate.status');
        const error = _statusFrameError(status);
        if (error !== null) {
            throw error;
        }
        const message = status.message;
        const messageText = isPlainRecord(message) ? textFromParts(message.parts) : '';
        if (status.state === 'TASK_STATE_COMPLETED') {
            if (stream.answer.trim() === '' && messageText.trim() !== '') {
                stream.answer = messageText;
            }
            stream.phase = 'completed';
            stream.completed = true;
        } else if (messageText !== '') {
            stream.activity = messageText;
        }
        return;
    }
    if (unwrapped.frameKind !== 'artifactUpdate') {
        return;
    }
    const artifact = _requireObject(unwrapped.event.artifact, 'artifactUpdate.artifact');
    if (artifact.name === RESPONSE_ARTIFACT_NAME) {
        const chunk = textFromParts(artifact.parts);
        if (chunk !== '') {
            stream.answer = `${stream.answer}${chunk}`;
            stream.phase = 'answering';
        }
    }
}

function _errorMessage(error: unknown) {
    if (error instanceof Error && typeof error.message === 'string' && error.message !== '') {
        return error.message;
    }
    return String(error);
}

function _publicSearchRuntimeUnavailable(detail: string) {
    return detail.includes('sandbox');
}

function _publicSearchErrorKind(detail: string, transportStatus: number, errorBody: unknown = null) {
    const message = _requireString(detail, 'public search error detail');
    if (message === 'search_quota_exhausted') {
        return 'search_quota_exhausted';
    }
    if (isPlainRecord(errorBody)) {
        const errorCode = errorBody.error_code;
        if (errorCode === 'search_check_result' || errorCode === 'search_check_expired') return errorCode;
        if (typeof errorCode === 'string' && errorCode === 'search_quota_exhausted') {
            return 'search_quota_exhausted';
        }
    }
    if (message.startsWith("Нода '") && message.includes('превышен лимит времени выполнения')) {
        return 'search_timeout';
    }
    if (message === 'All connection attempts failed') {
        return 'search_service_unavailable';
    }
    if (message === 'A2A stream finished before search/serp/completed') {
        return 'search_stream_incomplete';
    }
    if (_publicSearchRuntimeUnavailable(message)) {
        return 'search_runtime_unavailable';
    }
    if (transportStatus === 502 || transportStatus === 503) {
        return 'search_service_unavailable';
    }
    return 'search_failed';
}

function _publicSearchErrorStatus(kind: string, transportStatus: number) {
    const errorKind = _requirePublicSearchErrorKind(kind, 'public search error kind');
    if (errorKind === 'search_timeout') {
        return 504;
    }
    if (errorKind === 'search_service_unavailable' || errorKind === 'search_runtime_unavailable') {
        return 503;
    }
    if (errorKind === 'search_quota_exhausted') {
        return 429;
    }
    if (typeof transportStatus !== 'number' || !Number.isFinite(transportStatus)) {
        throw new Error('public search transport status must be finite number');
    }
    return transportStatus;
}

function _isPublicSearchSessionFresh(session: PublicSearchSession, mode: string) {
    const sessionMode = _requirePublicSearchSessionMode(mode, 'public search session mode');
    if (session.branch_id !== sessionMode) {
        return false;
    }
    const expiresAtMs = instantMilliseconds(session.expires_at);
    return Date.now() < expiresAtMs - PUBLIC_SEARCH_SESSION_EXPIRY_SKEW_MS;
}

function _rememberPublicSearchSession(session: PublicSearchSession) {
    publicSearchSessionByMode.set(session.branch_id, session);
}

async function _issuePublicSearchSession(mode: string, action: 'run' | 'serp' | 'source', runId?: string) {
    const sessionMode = _requirePublicSearchSessionMode(mode, 'public search session mode');
    if (action !== 'run') {
        const cachedSession = publicSearchSessionByMode.get(sessionMode);
        if (cachedSession !== undefined && _isPublicSearchSessionFresh(cachedSession, sessionMode)) {
            return cachedSession;
        }
    }
    const session = _normalizeSession(await httpRequest({
        method: 'POST',
        url: '/frontend/api/public/search/session',
        credentials: 'same-origin',
        body: {
            mode: sessionMode,
            origin: _windowOrigin(),
            expires_in_seconds: 300,
            action,
            run_id: runId,
        },
    }));
    _rememberPublicSearchSession(session);
    return session;
}

async function _runPublicSearch({ payload: request, ctx, event }: { payload: SearchCommand; ctx: EffectCtx; event: PlatformEvent }) {
    if (!ctx || typeof ctx.dispatch !== 'function') {
        throw new Error('frontend/public_search_run: ctx.dispatch required');
    }
    if (!event || typeof event.id !== 'string' || event.id === '') {
        throw new Error('frontend/public_search_run: event.id required');
    }
    const saved = pendingRead;
    if ('check' in request && saved?.stream.run_id !== request.run_id) throw _unavailableSearchRead();
    pendingRead = null;
    const stream = 'check' in request ? saved?.stream : _streamFromRunPayload(request);
    if (!stream) throw _unavailableSearchRead();
    const controller = new AbortController();
    _replaceActiveSearchRun(request.run_id, controller);
    const { signal } = controller;
    const publisher = _createStreamPublisher(ctx, event.id, stream);
    publisher.publish(true);
    try {
        let read: SearchRead;
        let message: Parameters<typeof buildUserMessage>[0] | undefined;
        let variables: Record<string, unknown> | null = null;
        if ('check' in request) {
            if (!saved || instantMilliseconds(saved.task.session.expires_at) <= Date.now()) throw _unavailableSearchRead();
            read = saved;
        } else {
            const files = takePendingPublicSearchRunFiles(request.run_id);
            const session = await _issuePublicSearchSession(request.mode, 'run', request.run_id);
            signal.throwIfAborted();
            stream.remaining_units = session.remaining_units;
            stream.research_units = session.research_units;
            const uploaded = files.length > 0
                ? await uploadPublicSearchFilesForA2a(files, { tokenType: session.token_type, token: session.token })
                : [];
            signal.throwIfAborted();
            read = { task: _createSearchTask(session), stream, fold: _createStateFold() };
            message = { text: request.query, files: uploaded };
            variables = { search_history: request.history, search_language: request.language };
        }
        const settled = await _followSearch(read.task, stream, signal, frame => {
            const hadText = Boolean(stream.answer || stream.report);
            const immediate = _applySearchFrame(stream, read.fold, frame);
            publisher.publish(immediate || (!hadText && Boolean(stream.answer || stream.report)));
        }, message, variables);
        signal.throwIfAborted();
        if (!settled) {
            _publishStream(ctx, event.id, stream);
            pendingRead = read;
            throw new HttpError('search_check_result', 503, { error_code: 'search_check_result' });
        }
    } finally {
        publisher.cancel();
        _clearActiveSearchRun(request.run_id, controller);
    }
    if (stream.completed !== true) {
        throw new Error('A2A stream finished before search/serp/completed');
    }
    _publishStream(ctx, event.id, stream);
    return _normalizeStreamPayload(stream);
}

function _sourceDescribeMessage(request: SourceDescribeRequest) {
    const source = request.source;
    const displayUrl = source.display_url !== '' ? source.display_url : source.url;
    return [
        'AI SOURCE DESCRIBE',
        '',
        `Исходный запрос: ${request.query}`,
        '',
        'Источник:',
        `Title: ${source.title}`,
        `URL: ${source.url}`,
        `Display URL: ${displayUrl}`,
        `Provider: ${source.provider}`,
        `Rank: ${source.rank}`,
        `Snippet: ${source.snippet}`,
        '',
        'Задача: загляни внутрь этого источника и кратко объясни, что там есть и почему это релевантно исходному запросу.',
    ].join('\n');
}

async function _runPublicSearchSourceDescribe({ payload, ctx, event }: { payload: unknown; ctx: EffectCtx; event: PlatformEvent }) {
    if (!ctx || typeof ctx.dispatch !== 'function') {
        throw new Error('frontend/public_search_source_describe: ctx.dispatch required');
    }
    if (!event || typeof event.id !== 'string' || event.id === '') {
        throw new Error('frontend/public_search_source_describe: event.id required');
    }
    const request = _normalizeSourceDescribePayload(payload);
    const session = await _issuePublicSearchSession(request.mode, 'source');
    const sourceStream = _sourceStreamFromPayload(request);
    _publishSourceDescribeStream(ctx, event.id, sourceStream);

    await _followSearch(_createSearchTask(session), sourceStream, new AbortController().signal, frame => {
        _applySourceDescribeFrame(sourceStream, frame);
        _publishSourceDescribeStream(ctx, event.id, sourceStream);
    }, { text: _sourceDescribeMessage(request) });
    if (sourceStream.completed !== true) {
        throw new Error('A2A stream finished before source description completed');
    }
    _publishSourceDescribeStream(ctx, event.id, sourceStream);
    return _normalizeSourceDescribeStream(sourceStream);
}

// A2A публикует только первую страницу, в том числе в последнем кадре.
// Страницы из /serp/more принадлежат конкретному запуску и порядку выдачи.
function _mergeSearchFrame(previous: PublicSearchStream, frame: PublicSearchStream): PublicSearchStream {
    if (previous.run_id !== frame.run_id || previous.serp_cache_key !== frame.serp_cache_key
        || previous.rank_stage !== frame.rank_stage || frame.serp_cache_key === ''
        || previous.results_offset <= frame.results.length) return frame;
    return {
        ...frame,
        results: [...frame.results, ...previous.results.slice(frame.results.length)],
        results_offset: previous.results_offset,
        total_count: previous.total_count,
        has_more: previous.has_more,
    };
}

interface SearchState extends AsyncOpSlice<PublicSearchStream> {
    stream: PublicSearchStream;
    active_run_id: string;
    error_kind: string;
    error_detail: string;
    cacheKey: string;
    parents: string[];
    recent: { key: string; parents: string[]; stream: PublicSearchStream }[];
}

export const publicSearchRunOp = createAsyncOp<PublicSearchStream, SearchState, { reset: string; restore: string }>({
    name: 'frontend/public_search_run',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/public/search/session' },
    extraInitial: { parents: [], recent: [], cacheKey: '', stream: _emptyStream(), active_run_id: '', error_kind: '', error_detail: '' },
    extraEvents: { STREAM_EVENT: 'stream_event', SERP_APPEND: 'serp_append' },
    actions: { reset: 'reset', restore: 'restore' },
    extraEffect: (event, _ctx, events) => {
        if (event.type === events.RESET || event.type === events.RESTORE) {
            pendingRead = null;
            activeSearchRun?.controller.abort();
        }
    },
    extraReducer: (state, event, events) => {
        if (event.type === events.RESTORE || event.type === events.RESET) {
            const key = event.type === events.RESTORE ? _requireNonEmptyString(_requireObject(event.payload, 'restore').key, 'restore key') : '';
            const saved = state.recent.find((item) => item.key === key);
            if (key && !saved) throw new Error('Search was not saved');
            return {
                ...state,
                busy: false,
                cacheKey: key,
                parents: saved ? saved.parents : [],
                recent: saved ? state.recent : [],
                lastRequest: null,
                lastRequestId: null,
                stream: saved ? { ...saved.stream, remaining_units: null, research_units: null } : _emptyStream(),
                active_run_id: '',
                error_kind: '',
                error_detail: '',
                lastResult: null,
                error: null,
            };
        }
        if (event.type === events.SERP_APPEND) {
            const payload = _requireObject(event.payload, 'serp_append payload');
            const stream = state.stream;
            if (payload.run_id !== stream.run_id || payload.serp_cache_key !== stream.serp_cache_key
                || payload.offset !== stream.results_offset || stream.has_more !== true) {
                return state;
            }
            const appended = _normalizeResults(payload.results);
            const hasMore = _requireBoolean(payload.has_more, 'serp_append.has_more');
            const totalCount = _requireNumber(payload.total_count, 'serp_append.total_count');
            const mergedResults = [...stream.results, ...appended];
            const updated = {
                ...stream,
                results: mergedResults,
                has_more: hasMore,
                total_count: totalCount,
                results_offset: mergedResults.length,
            };
            return {
                ...state,
                stream: updated,
                recent: state.recent.map((entry) => entry.stream.run_id === updated.run_id
                    ? { ...entry, stream: updated } : entry),
            };
        }
        if (event.type === events.REQUESTED) {
            const request = _normalizeRunPayload(event.payload);
            if ('check' in request) {
                if (state.stream.run_id !== request.run_id) return { ...state, busy: Boolean(state.active_run_id) };
                return { ...state, active_run_id: request.run_id, error_kind: '', error_detail: '' };
            }
            return {
                ...state,
                parents: request.parents,
                cacheKey: request.cacheKey,
                active_run_id: request.run_id,
                stream: _streamFromRunPayload(request),
                error_kind: '',
                error_detail: '',
            };
        }
        if (event.type === events.STREAM_EVENT) {
            const payload = _requireObject(event.payload, 'stream event payload');
            const stream = _normalizeStreamPayload(payload.stream);
            if (stream.run_id !== state.active_run_id) {
                return state;
            }
            return { ...state, stream: _mergeSearchFrame(state.stream, stream) };
        }
        if (event.type === events.SUCCEEDED) {
            const payload = _requireObject(event.payload, 'succeeded payload');
            const stream = _normalizeStreamPayload(payload.result);
            if (stream.run_id !== state.active_run_id) {
                return {
                    ...state,
                    busy: state.active_run_id !== '',
                    error: state.error_kind === '' ? null : state.error_kind,
                    lastResult: state.stream.completed ? state.stream : null,
                };
            }
            const completed = _mergeSearchFrame(state.stream, stream);
            const recent = state.recent.filter((entry) => entry.key !== state.cacheKey);
            if (state.cacheKey && completed.completed) recent.unshift({ key: state.cacheKey, parents: state.parents, stream: completed });
            return { ...state, active_run_id: '', stream: completed, recent: recent.slice(0, 8), error_kind: '', error_detail: '' };
        }
        if (event.type === events.FAILED) {
            const failed = _normalizeFailedRunPayload(event);
            if (failed.run_id !== state.active_run_id) {
                return {
                    ...state,
                    busy: state.active_run_id !== '',
                    error: state.error_kind === '' ? null : state.error_kind,
                    lastResult: state.stream.completed ? state.stream : null,
                };
            }
            return {
                ...state,
                active_run_id: '',
                error_kind: failed.error_kind,
                error_detail: failed.detail,
            };
        }
        return state;
    },
    request: async (args) => {
        const request = _normalizeRunPayload(args.payload);
        try {
            return await _runPublicSearch({ ...args, payload: request });
        } catch (error) {
            const detail = _errorMessage(error);
            const transportStatus = error instanceof HttpError ? error.status : 502;
            const errorBody = error instanceof HttpError ? error.body : null;
            const errorKind = _publicSearchErrorKind(detail, transportStatus, errorBody);
            const status = _publicSearchErrorStatus(errorKind, transportStatus);
            throw new HttpError(errorKind, status, {
                detail: errorKind.startsWith('search_check_') ? '' : detail,
                error_kind: errorKind,
                run_id: request.run_id,
            });
        }
    },
});

export const publicSearchSerpMoreOp = createAsyncOp({
    name: 'frontend/public_search_serp_more',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/public/search/serp/more' },
    request: async ({ payload, ctx, event }) => {
        if (!ctx || typeof ctx.dispatch !== 'function') {
            throw new Error('frontend/public_search_serp_more: ctx.dispatch required');
        }
        if (!event || typeof event.id !== 'string' || event.id === '') {
            throw new Error('frontend/public_search_serp_more: event.id required');
        }
        const body = _requireObject(payload, 'serp_more payload');
        const mode = _requirePublicSearchSessionMode(body.mode, 'serp_more.mode');
        const runId = _requireNonEmptyString(body.run_id, 'serp_more.run_id');
        const serpCacheKey = _requireNonEmptyString(body.serp_cache_key, 'serp_more.serp_cache_key');
        const offset = _requireNumber(body.offset, 'serp_more.offset');
        const limit = _requireNumber(body.limit, 'serp_more.limit');
        const session = await _issuePublicSearchSession(mode, 'serp');
        const response = _requireObject(await httpRequest({
            method: 'POST',
            url: '/frontend/api/public/search/serp/more',
            credentials: 'same-origin',
            headers: { Authorization: `${session.token_type} ${session.token}` },
            body: {
                serp_cache_key: serpCacheKey,
                offset,
                limit,
            },
        }), 'serp_more response');
        const page = {
            results: _normalizeResults(response.results),
            has_more: _requireBoolean(response.has_more, 'serp_more.has_more'),
            total_count: _requireNumber(response.total_count, 'serp_more.total_count'),
        };
        if (page.has_more && page.results.length === 0) {
            throw new Error('serp_more: empty page cannot advance offset');
        }
        ctx.dispatch(
            'frontend/public_search_run/serp_append',
            { ...page, run_id: runId, serp_cache_key: serpCacheKey, offset },
            { causation_id: event.id, source: 'http' },
        );
        return page;
    },
});

export const publicSearchSerpClickOp = createAsyncOp({
    name: 'frontend/public_search_serp_click',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/public/search/serp/click' },
    request: async ({ payload }) => {
        const body = _requireObject(payload, 'serp_click payload');
        const mode = _requireSearchRunMode(body.mode, 'serp_click.mode');
        const query = _requireNonEmptyString(body.query, 'serp_click.query');
        const url = _requireNonEmptyString(body.url, 'serp_click.url');
        const position = _requireNumber(body.position, 'serp_click.position');
        const provider = _requireString(body.provider, 'serp_click.provider');
        const searchIndexId = _requireString(body.search_index_id, 'serp_click.search_index_id');
        const serpCacheKey = _requireString(body.serp_cache_key, 'serp_click.serp_cache_key');
        const session = await _issuePublicSearchSession(mode, 'serp');
        await httpRequest({
            method: 'POST',
            url: '/frontend/api/public/search/serp/click',
            credentials: 'same-origin',
            headers: { Authorization: `${session.token_type} ${session.token}` },
            body: {
                query,
                mode,
                url,
                position,
                provider,
                search_index_id: searchIndexId,
                serp_cache_key: serpCacheKey,
            },
        });
        return { logged: true };
    },
});

interface SourceDescribeState extends AsyncOpSlice<SourceDescribeStream> {
    descriptions: Record<string, SourceDescribeStream>;
    active_url: string;
}

export const publicSearchSourceDescribeOp = createAsyncOp<SourceDescribeStream, SourceDescribeState, { reset: string }>({
    name: 'frontend/public_search_source_describe',
    silent: true,
    restMirror: { method: 'POST', path: '/frontend/api/public/search/session' },
    extraInitial: { descriptions: {}, active_url: '' },
    extraEvents: { STREAM_EVENT: 'stream_event' },
    actions: { reset: 'reset' },
    extraReducer: (state, event, events) => {
        if (event.type === events.RESET) {
            return {
                ...state, descriptions: {}, active_url: '', lastRequest: null, lastRequestId: null,
                lastResult: null, error: null, busy: false,
            };
        }
        if (event.type === events.FAILED || event.type === events.SUCCEEDED || event.type === events.STREAM_EVENT) {
            if (event.meta.causation_id !== state.lastRequestId) {
                const active = state.descriptions[state.active_url];
                return { ...state, busy: Boolean(active && !active.completed), error: null, lastResult: null };
            }
        }
        if (event.type !== events.REQUESTED && event.type !== events.STREAM_EVENT && event.type !== events.SUCCEEDED) {
            return state;
        }
        const payload = _requireObject(event.payload, 'source event');
        const stream = event.type === events.REQUESTED
            ? _sourceStreamFromPayload(_normalizeSourceDescribePayload(payload))
            : _normalizeSourceDescribeStream(event.type === events.STREAM_EVENT ? payload.source_stream : payload.result);
        return {
            ...state,
            descriptions: { ...state.descriptions, [stream.url]: stream },
            active_url: stream.url,
        };
    },
    request: async (args) => {
        try {
            return await _runPublicSearchSourceDescribe(args);
        } catch (error) {
            if (error instanceof HttpError) {
                throw error;
            }
            const message = _errorMessage(error);
            throw new HttpError(message, 502, { detail: message });
        }
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/public_search_run': typeof publicSearchRunOp;
        'frontend/public_search_serp_more': typeof publicSearchSerpMoreOp;
        'frontend/public_search_serp_click': typeof publicSearchSerpClickOp;
        'frontend/public_search_source_describe': typeof publicSearchSourceDescribeOp;
    }
}
