/**
 * System-only platform LLM model scoring — команды `frontend/llm_model_scores/*`
 * (REST-зеркало `apps/frontend/api/platform_llm_model_scores.py`).
 * Список валидируется fail-closed в `extraReducer` (`normalizeLlmModelScoreList`) и кладётся в `lastResult`.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';
import type {
    AIProviderErrorClass, FreeModelAccess, FreeProviderDiagnostics, LLMModelAvailability, LLMModelScoreItem, RankingBlock,
} from '@platform/lib/events/wire/frontend.gen.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import type { AsyncOpSlice } from '@platform/lib/events/factories/async-op.js';
import { requireUtcInstant } from '@platform/lib/utils/instant.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

function anyRecord(value: unknown): Record<string, unknown> | null {
    if (!isPlainRecord(value)) return null;
    const row: Record<string, unknown> = {};
    for (const [key, field] of Object.entries(value)) row[key] = field;
    return row;
}

const WS_TIMEOUT_MS = 30_000;

function enumGuard<T extends string>(allowed: ReadonlySet<string>) {
    return (value: unknown): value is T => typeof value === 'string' && allowed.has(value);
}

const AVAILABILITY = new Set(['available', 'cooldown', 'disabled', 'not_configured']);
const isAvailability = enumGuard<LLMModelAvailability>(AVAILABILITY);
const ERROR_CLASS = new Set([
    'rate_limited',
    'payment_required',
    'auth_rejected',
    'probe_denied',
    'timeout',
    'transient',
    'http_error',
    'transport',
    'content_filter',
    'unspecified',
]);

function _requireString(value: unknown, label: string) {
    if (typeof value !== 'string' || value === '') {
        throw new Error(`llm_model_scores: ${label} must be a non-empty string`);
    }
    return value;
}

function _optionalString(value: unknown, label: string) {
    if (value === null) {
        return null;
    }
    if (typeof value !== 'string') {
        throw new Error(`llm_model_scores: ${label} must be a string or null`);
    }
    return value;
}

function _optionalNumber(value: unknown, label: string) {
    if (value === null) {
        return null;
    }
    if (typeof value !== 'number' || !Number.isFinite(value)) {
        throw new Error(`llm_model_scores: ${label} must be a finite number or null`);
    }
    return value;
}

const isErrorClass = enumGuard<AIProviderErrorClass>(ERROR_CLASS);

function _optionalErrorClass(value: unknown, label: string) {
    if (value === null) {
        return null;
    }
    if (!isErrorClass(value)) {
        throw new Error(`llm_model_scores: ${label} is not a known error_class`);
    }
    return value;
}

const isRestriction = enumGuard<RankingBlock>(new Set([
    'charge_review', 'price_expired', 'price_unverified', 'pool_disabled', 'model_unavailable',
    'window_missing', 'privacy_blocked', 'route_not_configured', 'route_blocked', 'route_no_proxy',
    'spend_unconfirmed', 'spend_expired', 'spend_changed', 'spend_quota_missing', 'quota_wait',
    'outside_selection', 'awaiting_refresh', 'local_unavailable',
] satisfies RankingBlock[]));

function modelAccess(value: unknown): FreeModelAccess {
    if (!isPlainRecord(value)) throw new Error('Missing model access');
    const { origin, context_length, restrictions: reasons } = value;
    if (origin !== 'local' && origin !== 'account' && origin !== 'manual' && origin !== 'zero_price') {
        throw new Error('Invalid model origin');
    }
    if (context_length !== null && (typeof context_length !== 'number' || !Number.isSafeInteger(context_length) || context_length <= 0)) {
        throw new Error('Invalid context window');
    }
    if (!Array.isArray(reasons) || !reasons.every(isRestriction)) throw new Error('Invalid model restrictions');
    return { origin, context_length, restrictions: reasons };
}

function isBreakdown(value: unknown): value is Record<string, number> {
    return isPlainRecord(value) && Object.values(value).every(Number.isFinite);
}

export function normalizeLlmModelScoreItem(raw: Record<string, unknown>): LLMModelScoreItem {
    if (!raw || typeof raw !== 'object') {
        throw new Error('llm_model_scores: item must be an object');
    }
    if (typeof raw.score !== 'number' || !Number.isFinite(raw.score)) {
        throw new Error('llm_model_scores: score must be a finite number');
    }
    if (typeof raw.enabled !== 'boolean') {
        throw new Error('llm_model_scores: enabled must be a boolean');
    }
    if (!isAvailability(raw.availability)) {
        throw new Error('llm_model_scores: availability is required');
    }
    if (typeof raw.editorial_prior !== 'number' || !Number.isFinite(raw.editorial_prior)) {
        throw new Error('llm_model_scores: editorial_prior must be a finite number');
    }
    if (!isBreakdown(raw.score_breakdown)) {
        throw new Error('llm_model_scores: score_breakdown must be an object');
    }
    if (raw.capability !== 'llm_chat') throw new Error('llm_model_scores: expected llm_chat');
    const health = raw.chat_health;
    if (health !== null && health !== 'insufficient' && health !== 'measured' && health !== 'degraded') {
        throw new Error('llm_model_scores: unknown chat health');
    }
    const samples = _optionalNumber(raw.chat_samples, 'chat_samples');
    const failures = _optionalNumber(raw.chat_failures, 'chat_failures');
    const p90 = _optionalNumber(raw.chat_p90_ms, 'chat_p90_ms');
    if (health === null ? samples !== null || failures !== null || p90 !== null
        : samples === null || failures === null || !Number.isSafeInteger(samples) || !Number.isSafeInteger(failures)
        || failures < 0 || failures > samples || (p90 !== null && p90 <= 0)) {
        throw new Error('llm_model_scores: inconsistent chat observations');
    }
    if (typeof raw.has_overlay_row !== 'boolean') {
        throw new Error('llm_model_scores: has_overlay_row must be a boolean');
    }
    const access = modelAccess(raw.access);
    if (typeof raw.in_auto !== 'boolean' || raw.in_auto !== (
        raw.enabled && raw.availability === 'available' && access.context_length !== null && !access.restrictions.length
    )) throw new Error('Inconsistent Auto availability');
    return {
        access, in_auto: raw.in_auto,
        provider: _requireString(raw.provider, 'provider'),
        model_id: _requireString(raw.model_id, 'model_id'),
        capability: raw.capability,
        score: raw.score,
        chat_health: health, chat_samples: samples, chat_failures: failures, chat_p90_ms: p90,
        enabled: raw.enabled,
        editorial_prior: raw.editorial_prior,
        note: _optionalString(raw.note, 'note'),
        has_overlay_row: raw.has_overlay_row,
        intelligence_index: _optionalNumber(raw.intelligence_index, 'intelligence_index'),
        coding_index: _optionalNumber(raw.coding_index, 'coding_index'),
        agentic_index: _optionalNumber(raw.agentic_index, 'agentic_index'),
        score_breakdown: raw.score_breakdown,
        updated_by_user_id: _optionalString(raw.updated_by_user_id, 'updated_by_user_id'),
        created_at: _optionalString(raw.created_at, 'created_at'),
        updated_at: _optionalString(raw.updated_at, 'updated_at'),
        availability: raw.availability,
        cooldown_seconds: _optionalNumber(raw.cooldown_seconds, 'cooldown_seconds'),
        error_class: _optionalErrorClass(raw.error_class, 'error_class'),
        error_text: _optionalString(raw.error_text, 'error_text'),
        http_status: _optionalNumber(raw.http_status, 'http_status'),
    };
}

function providerDiagnostics(value: unknown): FreeProviderDiagnostics {
    const data = anyRecord(value);
    if (!data) throw new Error('Missing Free diagnostics');
    const spend = data.spend;
    if (spend !== 'automatic' && spend !== 'confirmed' && spend !== 'unconfirmed' && spend !== 'expired'
        && spend !== 'changed' && spend !== 'quota_missing') {
        throw new Error('Invalid Free spend status');
    }
    const route = data.route;
    if (route !== 'not_configured' && route !== 'blocked' && route !== 'no_proxy'
        && route !== 'direct' && route !== 'direct_then_proxy' && route !== 'proxy_then_direct' && route !== 'proxy') {
        throw new Error('Invalid Free route');
    }
    const count = (field: string) => {
        const n = data[field];
        if (typeof n !== 'number' || !Number.isSafeInteger(n) || n < 0) throw new Error('Invalid Free count');
        return n;
    };
    if (typeof data.managed !== 'boolean' || typeof data.quota_required !== 'boolean' ||
        typeof data.quota_managed !== 'boolean' || typeof data.version !== 'string' || !/^[a-f0-9]{64}$/.test(data.version)) {
        throw new Error('Invalid Free policy');
    }
    const limit = (field: string) => {
        const value = isPlainRecord(data.quota) ? data.quota[field] : null;
        if (typeof value !== 'number' || !Number.isSafeInteger(value) || value <= 0) throw new Error('Invalid Free quota');
        return value;
    };
    const quota = data.quota === null ? null : {
        requests_per_minute: limit('requests_per_minute'), requests_per_day: limit('requests_per_day'),
        project_requests_per_minute: limit('project_requests_per_minute'),
    };
    return {
        version: data.version, managed: data.managed, key_count: count('key_count'),
        valid_until: data.valid_until === null ? null : requireUtcInstant(data.valid_until),
        daily_remaining: data.daily_remaining == null ? null : count('daily_remaining'),
        quota, quota_required: data.quota_required, quota_managed: data.quota_managed,
        route, spend, eligible: count('eligible'), charge_review: count('charge_review'), expired: count('expired'),
        privacy_blocked: count('privacy_blocked'), quota_wait_seconds: count('quota_wait_seconds'),
    };
}

export function normalizeLlmProviderRuntimeStatus(raw: Record<string, unknown>) {
    if (!raw || typeof raw !== 'object') {
        throw new Error('llm_model_scores: provider status must be an object');
    }
    if (typeof raw.configured !== 'boolean') {
        throw new Error('llm_model_scores: configured must be a boolean');
    }
    if (!isAvailability(raw.availability)) {
        throw new Error('llm_model_scores: provider availability is required');
    }
    if (typeof raw.model_count !== 'number' || !Number.isFinite(raw.model_count)) {
        throw new Error('llm_model_scores: model_count must be a finite number');
    }
    if (typeof raw.blocked_model_count !== 'number' || !Number.isFinite(raw.blocked_model_count)) {
        throw new Error('llm_model_scores: blocked_model_count must be a finite number');
    }
    return {
        provider: _requireString(raw.provider, 'provider'),
        configured: raw.configured,
        diagnostics: providerDiagnostics(raw.diagnostics),
        availability: raw.availability,
        model_count: raw.model_count,
        blocked_model_count: raw.blocked_model_count,
        cooldown_seconds: _optionalNumber(raw.cooldown_seconds, 'cooldown_seconds'),
        error_class: _optionalErrorClass(raw.error_class, 'error_class'),
        error_text: _optionalString(raw.error_text, 'error_text'),
        http_status: _optionalNumber(raw.http_status, 'http_status'),
        last_probe: _optionalProbeSnapshot(raw.last_probe, 'last_probe'),
    };
}

function _optionalProbeSnapshot(value: unknown, label: string) {
    if (value === null) {
        return null;
    }
    const probe = anyRecord(value);
    if (probe === null) {
        throw new Error(`llm_model_scores: ${label} must be an object or null`);
    }
    const ok = probe.ok;
    if (typeof ok !== 'boolean') {
        throw new Error(`llm_model_scores: ${label}.ok must be a boolean`);
    }
    return {
        provider: _requireString(probe.provider, `${label}.provider`),
        probed_at: _requireString(probe.probed_at, `${label}.probed_at`),
        ok,
        error_class: _optionalErrorClass(probe.error_class, `${label}.error_class`),
        error_text: _optionalString(probe.error_text, `${label}.error_text`),
        http_status: _optionalNumber(probe.http_status, `${label}.http_status`),
        smoke_model: _optionalString(probe.smoke_model, `${label}.smoke_model`),
    };
}

export function normalizeLlmModelScoreList(raw: Record<string, unknown>) {
    if (!raw || typeof raw !== 'object') {
        throw new Error('llm_model_scores: response must be an object');
    }
    if (!Array.isArray(raw.items)) {
        throw new Error('llm_model_scores: items must be an array');
    }
    if (!Array.isArray(raw.providers)) {
        throw new Error('llm_model_scores: providers must be an array');
    }
    return {
        items: raw.items.map(normalizeLlmModelScoreItem),
        providers: raw.providers.map(normalizeLlmProviderRuntimeStatus),
    };
}

type ScoreSlice = AsyncOpSlice<ReturnType<typeof normalizeLlmModelScoreList>>;

function _normalizedListReducer(state: ScoreSlice, event: PlatformEvent, events: Readonly<Record<string, string>>): ScoreSlice {
    if (event.type === events.SUCCEEDED) {
        const payload = anyRecord(event.payload);
        const result = payload === null ? null : anyRecord(payload.result);
        if (result === null) {
            throw new Error('llm_model_scores: response must be an object');
        }
        return { ...state, lastResult: normalizeLlmModelScoreList(result) };
    }
    return state;
}

export const llmModelScoresLoadOp = createAsyncOp({
    name: 'frontend/llm_model_scores_load',
    latestResultOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/llm_model_scores/list_requested',
    restMirror: { method: 'GET', path: '/frontend/api/platform/llm-model-scores' },
    extraReducer: _normalizedListReducer,
});

export const llmModelScoreUpsertOp = createAsyncOp({
    name: 'frontend/llm_model_score_upsert',
    successToastKey: 'frontend:settings_page.model_scoring.toast_saved',
    errorToastKey: 'frontend:settings_page.model_scoring.toast_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/llm_model_scores/upsert_requested',
    restMirror: { method: 'PUT', path: '/frontend/api/platform/llm-model-scores' },
    onSuccess: (ctx) => {
        ctx.dispatch(llmModelScoresLoadOp.events.REQUESTED, null, { source: 'local' });
    },
});

export const llmModelScoreDeleteOp = createAsyncOp({
    name: 'frontend/llm_model_score_delete',
    successToastKey: 'frontend:settings_page.model_scoring.toast_deleted',
    errorToastKey: 'frontend:settings_page.model_scoring.toast_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/llm_model_scores/delete_requested',
    restMirror: { method: 'DELETE', path: '/frontend/api/platform/llm-model-scores/:capability/:provider/:model_id' },
    onSuccess: (ctx) => {
        ctx.dispatch(llmModelScoresLoadOp.events.REQUESTED, null, { source: 'local' });
    },
});

export const llmModelSpendOp = createAsyncOp({
    name: 'frontend/llm_model_spend',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/llm_model_scores/decide_spend_requested',
    restMirror: { method: 'PUT', path: '/frontend/api/platform/llm-model-scores/spend' },
    successToastKey: 'frontend:settings_page.model_scoring.decision_saved',
    errorToastKey: 'frontend:settings_page.model_scoring.decision_failed',
    onSuccess: (ctx) => {
        ctx.dispatch(llmModelScoresLoadOp.events.REQUESTED, null, { source: 'local' });
    },
});

export const llmModelScoresRefreshCacheOp = createAsyncOp({
    name: 'frontend/llm_model_scores_refresh_cache',
    silent: true,
    extraReducer(state: AsyncOpSlice<string[]>, event, events) {
        if (event.type !== events.SUCCEEDED) return state;
        const result = anyRecord(event.payload)?.result;
        const failures = isPlainRecord(result) ? result.catalog_failures : null;
        if (!Array.isArray(failures) || !failures.every((name: unknown): name is string => typeof name === 'string')) {
            throw new Error('Invalid catalog refresh result');
        }
        return { ...state, lastResult: failures };
    },
    transport: 'ws',
    wsTimeoutMs: 60_000,
    commandType: 'frontend/llm_model_scores/refresh_cache_requested',
    restMirror: { method: 'POST', path: '/frontend/api/platform/llm-model-scores/refresh-cache' },
    onSuccess: (ctx) => {
        ctx.dispatch(llmModelScoresLoadOp.events.REQUESTED, null, { source: 'local' });
    },
});

export const llmModelScoresProbeProvidersOp = createAsyncOp({
    name: 'frontend/llm_model_scores_probe_providers',
    successToastKey: 'frontend:settings_page.model_scoring.toast_probe_done',
    errorToastKey: 'frontend:settings_page.model_scoring.toast_probe_failed',
    transport: 'ws',
    wsTimeoutMs: 60_000,
    commandType: 'frontend/llm_model_scores/probe_providers_requested',
    restMirror: { method: 'POST', path: '/frontend/api/platform/llm-model-scores/probe-providers' },
    extraReducer: _normalizedListReducer,
    onSuccess: (ctx) => {
        ctx.dispatch(llmModelScoresLoadOp.events.REQUESTED, null, { source: 'local' });
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/llm_model_spend': typeof llmModelSpendOp;
        'frontend/llm_model_scores_load': typeof llmModelScoresLoadOp;
        'frontend/llm_model_score_upsert': typeof llmModelScoreUpsertOp;
        'frontend/llm_model_score_delete': typeof llmModelScoreDeleteOp;
        'frontend/llm_model_scores_refresh_cache': typeof llmModelScoresRefreshCacheOp;
        'frontend/llm_model_scores_probe_providers': typeof llmModelScoresProbeProvidersOp;
    }
}
