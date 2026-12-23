/**
 * Ресурс api_keys — единственное определение домена API-ключей.
 *
 * Здесь живут события, slice, эффект и селекторы для управления ключами.
 * Никаких ручных reducer-case или httpRequest в effect-файлах: вся логика
 * декларативна.
 *
 * Особенность: при создании ключа BE возвращает одноразовый `secret`. Он не
 * хранится в обычном items[], а кладётся в `lastSecret` через extraReducer,
 * чтобы страница смогла показать баннер до явного `secret_dismissed`.
 *
 * Команды `frontend/api_keys/{list,create,update,remove}_requested`
 * (REST-зеркало `apps/frontend/api/api_keys.py`); скоупы — backend whitelist API_KEY_SCOPES.
 */

import { CoreEvents, createAsyncOp, createResourceCollection } from '@platform/lib/events/index.js';
import type { EffectCtx, PlatformEvent } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { ResourceCollectionSlice } from '@platform/lib/events/factories/resource-collection.js';
import type { ApiKeyListItem, RouterProjectBudget, RouterProjectCatalog } from '@platform/lib/events/wire/frontend.gen.js';
import { requireUtcInstant } from '@platform/lib/utils/instant.js';

import { readRouterBudget, readRouterPolicy, readRouterProject, readRouterCatalog } from '../../_helpers/router-key.js';

interface ApiKeysSlice extends ResourceCollectionSlice<ApiKeyListItem> {
    revealFor: string | null;
    lastSecret: { key_id: string; secret: string | null; rotated: boolean } | null;
}

function optionalUtcInstant(value: string | null | undefined): string | null {
    return value == null ? null : requireUtcInstant(value);
}

function mapApiKeyItem(raw: ApiKeyListItem): ApiKeyListItem {
    const { key_id, name, scopes, key_prefix, created_at, last_used, paused, revision } = raw;
    if (typeof paused !== 'boolean' || !Number.isSafeInteger(revision) || revision < 0
        || typeof key_id !== 'string' || !key_id || typeof name !== 'string'
        || typeof key_prefix !== 'string' || !key_prefix || !Array.isArray(scopes)
        || !scopes.every((scope: unknown): scope is string => typeof scope === 'string')) {
        throw new TypeError('Invalid API key record');
    }
    return {
        key_id, name, scopes, key_prefix, paused, revision,
        ...(raw.router_policy ? { router_policy: readRouterPolicy(raw.router_policy) } : {}),
        ...(raw.router_budget && raw.router_policy?.billing_mode === 'managed'
            ? { router_budget: readRouterBudget(raw.router_budget) } : {}),
        previous_valid_until: optionalUtcInstant(raw.previous_valid_until),
        previous_last_used: optionalUtcInstant(raw.previous_last_used),
        created_at: requireUtcInstant(created_at),
        last_used: last_used === null ? null : requireUtcInstant(last_used),
    };
}

function applyKeyChange(ctx: EffectCtx, result: ApiKeyListItem, event: PlatformEvent): void {
    // A delayed reply cannot reinsert a revoked key or overwrite a newer revision.
    const state = ctx.getState();
    if (!isPlainRecord(state)) return;
    const current = apiKeysResource.selectors.slice(state).byId[result.key_id];
    if (!current || current.revision >= result.revision) return;
    ctx.dispatch(apiKeysResource.events.UPDATED, { item: mapApiKeyItem(result) }, { causation_id: event.id, source: 'ws' });
}

function reloadKeys(ctx: EffectCtx): void {
    ctx.dispatch(apiKeysResource.events.LIST_REQUESTED, null, { source: 'local' });
}

export const routerKeyArchiveOp = createAsyncOp({
    name: 'frontend/router_key_archive',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'frontend/api_keys/archive_requested',
    restMirror: { method: 'GET', path: '/frontend/api/api-keys/archive' },
    silent: true,
    latestResultOnly: true,
});

export const routerKeyHistoryOp = createAsyncOp({
    name: 'frontend/router_key_history',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'frontend/api_keys/history_requested',
    restMirror: { method: 'GET', path: '/frontend/api/api-keys/history' },
    silent: true,
    latestResultOnly: true,
});

export const routerKeyRotationOp = createAsyncOp({
    name: 'frontend/router_key_rotation',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'frontend/api_keys/rotate_requested',
    restMirror: { method: 'POST', path: '/frontend/api/api-keys/:key_id/rotation' },
    successToastKey: 'frontend:api_keys_page.status_saved',
    errorToastKey: 'frontend:api_keys_page.rotation_failed',
    // Only the issuing view may keep a one-time secret.
    extraReducer: (state) => state.lastResult ? { ...state, lastResult: null } : state,
    onSuccess: applyKeyChange,
    onFailure: reloadKeys,
});

export const apiKeysResource = createResourceCollection<ApiKeyListItem, ApiKeysSlice, { dismissSecret: 'secret_dismissed' }>({
    name: 'frontend/api_keys',
    baseUrl: '/frontend/api/api-keys',
    idField: 'key_id',
    operations: ['list', 'create', 'update', 'remove'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    listFetchAllPages: true,
    toastKeys: {
        create: 'frontend:api_key_modal.toast_created',
        create_error: 'frontend:api_key_modal.err_create_failed',
        update: 'frontend:api_keys_page.toast_renamed',
        remove: 'frontend:api_keys_page.toast_revoked',
    },
    mapItem: mapApiKeyItem,
    extraInitial: { lastSecret: null, revealFor: null },
    actions: { dismissSecret: 'secret_dismissed' },
    extraReducer: (state, event, events) => {
        // Only the initiating view may reveal a result, including a delayed WS reply.
        const rotation = routerKeyRotationOp.events;
        if ((event.type === events.CREATE_REQUESTED && state.createLockEventId === event.id)
            || event.type === rotation.REQUESTED) {
            return { ...state, revealFor: event.id, lastSecret: null };
        }
        if ((event.type === events.CREATE_FAILED || event.type === rotation.FAILED) && state.revealFor === event.meta.causation_id) {
            return { ...state, revealFor: null };
        }
        const rotated = event.type === rotation.SUCCEEDED;
        if (event.type === events.CREATED || rotated) {
            if (!state.revealFor || state.revealFor !== event.meta.causation_id) return state;
            const payload = event.payload;
            const item = isPlainRecord(payload) ? (rotated ? payload.result : payload.item) : null;
            if (rotated && isPlainRecord(item)) {
                const key = typeof item.key_id === 'string' ? state.byId[item.key_id] : undefined;
                if (!key || typeof item.revision !== 'number' || key.revision > item.revision || item.secret === null) {
                    return { ...state, revealFor: null };
                }
            }
            if (isPlainRecord(item) && typeof item.key_id === 'string'
                && (typeof item.secret === 'string' || (item.secret === null && isPlainRecord(item.router_policy)))) {
                return { ...state, revealFor: null, lastSecret: { key_id: item.key_id, secret: item.secret, rotated } };
            }
            return { ...state, revealFor: null };
        }
        if (state.lastSecret && (event.type === events.REMOVED || event.type === events.LIST_LOADED)
            && !state.items.some(key => key.key_id === state.lastSecret?.key_id)) {
            return { ...state, lastSecret: null };
        }
        if ((state.lastSecret || state.revealFor) && (event.type === events.SECRET_DISMISSED
            || event.type === CoreEvents.ROUTER_ROUTE_CHANGED
            || event.type === CoreEvents.AUTH_COMPANY_SWITCHED || event.type === CoreEvents.AUTH_LOGGED_OUT
            || event.type === CoreEvents.AUTH_UNAUTHORIZED || event.type === CoreEvents.AUTH_ASSUMED_ANONYMOUS
            || (event.type === events.LIST_FAILED && state.listErrorCode === 'forbidden'))) {
            return { ...state, revealFor: null, lastSecret: null };
        }
        return state;
    },
});

export const routerCatalogResource = createResourceCollection<RouterProjectCatalog>({
    name: 'frontend/router_project_models',
    baseUrl: '/frontend/api/api-keys/project-models',
    idField: 'project_id',
    operations: ['list'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    listFetchAllPages: true,
    mapItem: readRouterCatalog,
});

export const routerProjectsResource = createResourceCollection<RouterProjectBudget>({
    name: 'frontend/router_project_limits',
    baseUrl: '/frontend/api/api-keys/project-limits',
    idField: 'project_id',
    operations: ['list'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    listFetchAllPages: true,
    mapItem: readRouterProject,
});

export const routerKeyPauseOp = createAsyncOp({
    name: 'frontend/router_key_pause',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'frontend/api_keys/pause_requested',
    restMirror: { method: 'PUT', path: '/frontend/api/api-keys/:key_id/pause' },
    successToastKey: 'frontend:api_keys_page.status_saved',
    errorToastKey: 'frontend:api_keys_page.status_failed',
    onSuccess: applyKeyChange,
    onFailure: reloadKeys,
});

export const routerActivityOp = createAsyncOp({
    name: 'frontend/router_project_activity',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    silent: true,
    commandType: 'frontend/router_project_activity/load_requested',
    restMirror: { method: 'GET', path: '/frontend/api/api-keys/project-activity' },
});

export const updateRouterLimitsOp = createAsyncOp({
    name: 'frontend/router_project_limits_update',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'frontend/router_project_limits/update_requested',
    restMirror: { method: 'PUT', path: '/frontend/api/api-keys/project-limits' },
    successToastKey: 'frontend:router_limits.saved',
    errorToastKey: 'frontend:router_limits.failed',
    onSuccess: (ctx) => {
        ctx.dispatch(routerProjectsResource.events.LIST_REQUESTED, null, { source: 'local' });
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/router_key_rotation': typeof routerKeyRotationOp;
        'frontend/router_key_archive': typeof routerKeyArchiveOp;
        'frontend/router_key_history': typeof routerKeyHistoryOp;
        'frontend/router_key_pause': typeof routerKeyPauseOp;
        'frontend/router_project_activity': typeof routerActivityOp;
        'frontend/router_project_models': typeof routerCatalogResource;
        'frontend/router_project_limits': typeof routerProjectsResource;
        'frontend/router_project_limits_update': typeof updateRouterLimitsOp;
        'frontend/api_keys': typeof apiKeysResource;
    }
}
