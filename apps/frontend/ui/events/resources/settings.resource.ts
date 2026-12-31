/**
 * Ресурсы настроек — профиль компании и AI-провайдеры (команды `frontend/company_settings/*`,
 * `frontend/ai_providers/*`; REST-зеркало `apps/frontend/api/settings.py`, `ai_providers.py`).
 *
 * Снимок AI-провайдеров несёт `public_host` — бренд подписей каталога резолвится по host браузера.
 * Мутации перезапрашивают снимок: overlay хранится в `Company.metadata`, push-события у него нет.
 */

import { CoreEvents, createAsyncOp } from '@platform/lib/events/index.js';
import type { EffectCtx } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { PROVIDER_BALANCES_UPDATED } from '../types.js';

const WS_TIMEOUT_MS = 8_000;

function requestLatestBalances(ctx: EffectCtx): void {
    const state = ctx.getState();
    if (!isPlainRecord(state) || !providerBalancesLoadOp.selectors.slice(state).lastRequestId) return;
    ctx.dispatch(providerBalancesLoadOp.events.REQUESTED, null, { source: 'local' });
}

export const providerBalancesLoadOp = createAsyncOp({
    name: 'frontend/provider_balances_load',
    silent: true,
    latestResultOnly: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/provider_balances/list_requested',
    restMirror: { method: 'GET', path: '/frontend/api/settings/provider-balances' },
    actions: { close: 'close' },
    extraEffect: (event, ctx) => {
        // The company event deliberately contains no amounts. Revalidate access on each read.
        if (event.type === PROVIDER_BALANCES_UPDATED) requestLatestBalances(ctx);
    },
    extraReducer: (state, event, events) => {
        if (event.type === events.CLOSE || event.type === CoreEvents.AUTH_COMPANY_SWITCHED
            || event.type === CoreEvents.AUTH_LOGGED_OUT || event.type === CoreEvents.AUTH_UNAUTHORIZED
            || event.type === CoreEvents.AUTH_ASSUMED_ANONYMOUS
            || (!state.lastRequestId && (event.type === events.SUCCEEDED || event.type === events.FAILED))) {
            return { ...state, busy: false, lastRequest: null, lastRequestId: null, lastResult: null, error: null };
        }
        return state;
    },
});

export const settingsLoadOp = createAsyncOp({
    name: 'frontend/settings_load',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/company_settings/get_requested',
    restMirror: { method: 'GET', path: '/frontend/api/settings/company' },
});

export const settingsUpdateOp = createAsyncOp({
    name: 'frontend/settings_update',
    successToastKey: 'frontend:settings_page.toast_saved',
    errorToastKey: 'frontend:settings_page.err_save_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/company_settings/update_requested',
    restMirror: { method: 'PATCH', path: '/frontend/api/settings/company' },
    onSuccess: (ctx) => {
        ctx.dispatch(settingsLoadOp.events.REQUESTED, null, { source: 'local' });
    },
});

// === AI providers ===

function _reloadAiProviders(ctx: EffectCtx) {
    ctx.dispatch(
        aiProvidersLoadOp.events.REQUESTED,
        { public_host: window.location.host },
        { source: 'local' },
    );
}

export const aiProvidersLoadOp = createAsyncOp({
    name: 'frontend/ai_providers_load',
    silent: true,
    latestResultOnly: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'frontend/ai_providers/snapshot_requested',
    restMirror: { method: 'GET', path: '/frontend/api/settings/ai-providers' },
});

export const aiConnectionChangeOp = createAsyncOp({
    name: 'frontend/ai_connection_change',
    successToastKey: 'frontend:settings_page.toast_saved',
    errorToastKey: 'frontend:settings_page.ai_providers.connection_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/ai_providers/connection_change_requested',
    restMirror: { method: 'PUT', path: '/frontend/api/settings/ai-providers/connections' },
    onSuccess: _reloadAiProviders,
});

export const aiProviderNetworkPutOp = createAsyncOp({
    name: 'frontend/ai_provider_network_put',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/ai_providers/network_update_requested',
    restMirror: { method: 'PUT', path: '/frontend/api/settings/ai-providers/network' },
});

export const aiProviderCapabilityPutOp = createAsyncOp({
    name: 'frontend/ai_provider_capability_put',
    successToastKey: 'frontend:settings_page.ai_providers.toast_capability_saved',
    errorToastKey: 'frontend:settings_page.ai_providers.toast_capability_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/ai_providers/capability_update_requested',
    restMirror: { method: 'PUT', path: '/frontend/api/settings/ai-providers/:capability' },
    onSuccess: _reloadAiProviders,
});

export const aiProviderCapabilityDeleteOp = createAsyncOp({
    name: 'frontend/ai_provider_capability_delete',
    successToastKey: 'frontend:settings_page.ai_providers.toast_capability_cleared',
    errorToastKey: 'frontend:settings_page.ai_providers.toast_capability_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/ai_providers/capability_remove_requested',
    restMirror: { method: 'DELETE', path: '/frontend/api/settings/ai-providers/:capability' },
    onSuccess: _reloadAiProviders,
});

export const aiProviderLlmContextPutOp = createAsyncOp({
    name: 'frontend/ai_provider_llm_context_put',
    successToastKey: 'frontend:settings_page.ai_providers.toast_context_saved',
    errorToastKey: 'frontend:settings_page.ai_providers.toast_context_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/ai_providers/llm_context_update_requested',
    restMirror: { method: 'PUT', path: '/frontend/api/settings/ai-providers/llm-context' },
    onSuccess: _reloadAiProviders,
});

export const aiProviderLlmContextDeleteOp = createAsyncOp({
    name: 'frontend/ai_provider_llm_context_delete',
    successToastKey: 'frontend:settings_page.ai_providers.toast_context_cleared',
    errorToastKey: 'frontend:settings_page.ai_providers.toast_context_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/ai_providers/llm_context_remove_requested',
    restMirror: { method: 'DELETE', path: '/frontend/api/settings/ai-providers/llm-context' },
    onSuccess: _reloadAiProviders,
});

export const aiCustomProviderCreateOp = createAsyncOp({
    name: 'frontend/ai_custom_provider_create',
    successToastKey: 'frontend:settings_page.ai_providers.toast_custom_created',
    errorToastKey: 'frontend:settings_page.ai_providers.toast_custom_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/ai_providers/custom_create_requested',
    restMirror: { method: 'POST', path: '/frontend/api/settings/ai-providers/custom' },
    onSuccess: _reloadAiProviders,
});

export const aiCustomProviderUpdateOp = createAsyncOp({
    name: 'frontend/ai_custom_provider_update',
    successToastKey: 'frontend:settings_page.ai_providers.toast_custom_updated',
    errorToastKey: 'frontend:settings_page.ai_providers.toast_custom_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/ai_providers/custom_update_requested',
    restMirror: { method: 'PATCH', path: '/frontend/api/settings/ai-providers/custom/:provider_id' },
    onSuccess: _reloadAiProviders,
});

export const aiCustomProviderDeleteOp = createAsyncOp({
    name: 'frontend/ai_custom_provider_delete',
    successToastKey: 'frontend:settings_page.ai_providers.toast_custom_deleted',
    errorToastKey: 'frontend:settings_page.ai_providers.toast_custom_failed',
    transport: 'ws',
    wsTimeoutMs: WS_TIMEOUT_MS,
    commandType: 'frontend/ai_providers/custom_remove_requested',
    restMirror: { method: 'DELETE', path: '/frontend/api/settings/ai-providers/custom/:provider_id' },
    onSuccess: _reloadAiProviders,
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/provider_balances_load': typeof providerBalancesLoadOp;
        'frontend/settings_load': typeof settingsLoadOp;
        'frontend/settings_update': typeof settingsUpdateOp;
        'frontend/ai_providers_load': typeof aiProvidersLoadOp;
        'frontend/ai_connection_change': typeof aiConnectionChangeOp;
        'frontend/ai_provider_network_put': typeof aiProviderNetworkPutOp;
        'frontend/ai_provider_capability_put': typeof aiProviderCapabilityPutOp;
        'frontend/ai_provider_capability_delete': typeof aiProviderCapabilityDeleteOp;
        'frontend/ai_provider_llm_context_put': typeof aiProviderLlmContextPutOp;
        'frontend/ai_provider_llm_context_delete': typeof aiProviderLlmContextDeleteOp;
        'frontend/ai_custom_provider_create': typeof aiCustomProviderCreateOp;
        'frontend/ai_custom_provider_update': typeof aiCustomProviderUpdateOp;
        'frontend/ai_custom_provider_delete': typeof aiCustomProviderDeleteOp;
    }
}
