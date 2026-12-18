import { catalogOption, type CatalogOption } from '@platform/lib/components/llm/model-choice.js';
import type { AsyncOpReducer, AsyncOpSlice } from '@platform/lib/events/factories/async-op.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

interface CatalogEntry {
    pending: string | null;
    error: string | null;
    options: CatalogOption[];
}

interface CatalogSlice extends AsyncOpSlice {
    byQuery: Record<string, CatalogEntry>;
}

export function catalogKey(capability: string, provider = ''): string {
    return JSON.stringify([capability, provider]);
}

// Primary and fallback editors share the bus. A terminal belongs to exactly one query.
export const reduceCatalog: AsyncOpReducer<CatalogSlice> = (state, event, events) => {
    if (event.type === events.REQUESTED) {
        const query = event.payload;
        if (!isPlainRecord(query) || typeof query.capability !== 'string'
            || (query.provider !== undefined && typeof query.provider !== 'string')) {
            throw new Error('AI catalog query requires capability and optional provider');
        }
        const key = catalogKey(query.capability, query.provider);
        const entry = { pending: event.id, error: null, options: [] };
        return { ...state, byQuery: { ...state.byQuery, [key]: entry } };
    }
    if (event.type !== events.SUCCEEDED && event.type !== events.FAILED) return state;
    const id = event.meta.causation_id;
    const key = id && Object.keys(state.byQuery).find(k => state.byQuery[k]?.pending === id);
    if (!key) return state;
    const options: CatalogOption[] = [];
    if (event.type === events.SUCCEEDED) {
        const result = state.lastResult;
        if (!isPlainRecord(result) || !Array.isArray(result.items)) throw new Error('AI catalog items required');
        for (const item of result.items) options.push(catalogOption(item));
    }
    const entry = { pending: null, error: state.error, options };
    return { ...state, byQuery: { ...state.byQuery, [key]: entry } };
};
