/**
 * Suggests — фоновые предложения NETWORKLE по выбранному namespace.
 *
 * Backend (`/networkle/api/v1/namespaces/{namespace}/suggests`):
 *   GET  /                    → OffsetPage[NetworkleSuggest]
 *   POST /{suggest_id}/resolve → NetworkleSuggest
 *   POST /{suggest_id}/dismiss → NetworkleSuggest
 */

import { createAsyncOp, rerunLastRequest } from '@platform/lib/events/index.js';
import { isPlainRecord, isPlatformEventType } from '@platform/lib/events/payload.js';
import { NETWORKLE_CATALOG_CHANGED } from '../types.js';

export const suggestsListOp = createAsyncOp({
    name: 'networkle/suggests_list',
    latestResultOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/suggests/list_requested',
    extraEffect(event, ctx) {
        if (!isPlatformEventType(event, NETWORKLE_CATALOG_CHANGED) || event.payload.collection !== 'suggests') return;
        const state = ctx.getState();
        if (!isPlainRecord(state) || suggestResolveOp.selectors.busy(state) || suggestDismissOp.selectors.busy(state)) return;
        rerunLastRequest(ctx, suggestsListOp);
    },
    restMirror: { method: 'GET', path: '/networkle/api/v1/namespaces/:namespace/suggests' },
    extraReducer: (state, event) => {
        if (
            event.type !== 'networkle/suggest_resolve/succeeded'
            && event.type !== 'networkle/suggest_dismiss/succeeded'
        ) {
            return state;
        }
        if (!isPlainRecord(event.payload)) {
            return state;
        }
        const result = event.payload.result;
        if (!isPlainRecord(result)) {
            return state;
        }
        const suggestId = result.suggest_id;
        if (typeof suggestId !== 'string') {
            return state;
        }
        const page = state.lastResult;
        if (!isPlainRecord(page)) {
            return state;
        }
        const items = page.items;
        if (!Array.isArray(items)) {
            return state;
        }
        const nextItems = items.filter((row) => {
            if (!isPlainRecord(row)) return Boolean(row);
            return row.suggest_id !== suggestId;
        });
        if (nextItems.length === items.length) {
            return state;
        }
        const total = page.total;
        if (typeof total !== 'number') {
            throw new Error('networkle/suggests_list extraReducer: page.total number required');
        }
        const nextTotal = total - 1;
        if (nextTotal < 0) {
            throw new Error('networkle/suggests_list extraReducer: page.total underflow');
        }
        return {
            ...state,
            lastResult: {
                ...page,
                items: nextItems,
                total: nextTotal,
            },
        };
    },
});

export const suggestResolveOp = createAsyncOp({
    name: 'networkle/suggest_resolve',
    successToastKey: 'networkle:toast.suggest.resolved',
    errorToastKey: 'networkle:toast.suggest.resolve_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/suggests/resolve_requested',
    restMirror: {
        method: 'POST',
        path: '/networkle/api/v1/namespaces/:namespace/suggests/:suggest_id/resolve',
    },
});

export const suggestDismissOp = createAsyncOp({
    name: 'networkle/suggest_dismiss',
    successToastKey: 'networkle:toast.suggest.dismissed',
    errorToastKey: 'networkle:toast.suggest.dismiss_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/suggests/dismiss_requested',
    restMirror: {
        method: 'POST',
        path: '/networkle/api/v1/namespaces/:namespace/suggests/:suggest_id/dismiss',
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/suggests_list': typeof suggestsListOp;
        'networkle/suggest_resolve': typeof suggestResolveOp;
        'networkle/suggest_dismiss': typeof suggestDismissOp;
    }
}
