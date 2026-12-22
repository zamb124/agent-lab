/**
 * Entities — сущности NETWORKLE (cursor-paginated по `created_at, id`).
 *
 * Backend (`/networkle/api/v1/entities`):
 *   POST   /query               → CursorPage[EntityResponse]
 *   GET    /aggregate           → { types: [...], statuses: [...], months: [...] }
 *   GET    /{entity_id}         → EntityResponse | JsonObject
 *   POST   /                    → EntityResponse
 *   PUT    /{entity_id}         → EntityResponse
 *   PUT    /bulk                → BulkUpdateResponse
 *   DELETE /{entity_id}         → 204
 *   POST   /merge               → EntityMergeResponse
 *   POST   /bulk-delete         → BulkDeleteResponse
 *   GET    /{entity_id}/card    → card bundle
 *
 * `networkle/entities_list` — основная cursor-лента с фильтрами namespace/типа/тегов/
 *   диапазона дат/режима поиска (text|semantic|hybrid).
 * `networkle/entity_update` — отдельный AsyncOp с PUT (ResourceCollection по умолчанию
 *   шлёт PATCH, что NETWORKLE не принимает). Payload = EntityUpdate + entity_id.
 * Лента `networkle/entities_list` остаётся HTTP: createCursorList шлёт UI-filters,
 * а команда `networkle/entities/query_requested` принимает EntitySearchQueryRequest.
 */

import {
    createResourceCollection,
    createAsyncOp,
    createCursorList,
    createForm,
    opSucceededResult,
    rerunLastRequest,
} from '@platform/lib/events/index.js';
import { namespaceNamePattern } from '../../_helpers/namespace-name.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { EntityResponse } from '@platform/lib/events/wire/networkle.gen.js';

const ENTITY_NAME_MAX = 256;
const ENTITY_DESCRIPTION_MAX = 4096;

function payloadRecord(payload: unknown): Record<string, unknown> | null {
    return isPlainRecord(payload) ? payload : null;
}

export const entitiesResource = createResourceCollection({
    name: 'networkle/entities',
    baseUrl: '/networkle/api/v1/entities',
    idField: 'entity_id',
    operations: ['get', 'create', 'remove'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    toastKeys: {
        create: 'networkle:toast.entity.created',
        create_error: 'networkle:toast.entity.create_failed',
        remove: 'networkle:toast.entity.removed',
        remove_error: 'networkle:toast.entity.remove_failed',
    },
    extraReducer: (state, event) => {
        if (event.type !== 'networkle/note/updated') {
            return state;
        }
        const payload = payloadRecord(event.payload);
        if (payload === null) {
            return state;
        }
        const noteId = payload.note_id;
        if (typeof noteId !== 'string' || noteId.length === 0) {
            return state;
        }
        if (payload.action === 'deleted') {
            if (!state.byId || !(noteId in state.byId)) {
                return state;
            }
            const byId = { ...state.byId };
            delete byId[noteId];
            const items = Array.isArray(state.items)
                ? state.items.filter((item) => item && item.entity_id !== noteId)
                : state.items;
            return { ...state, byId, items };
        }
        const note = payload.note;
        if (!isPlainRecord(note) || typeof note.entity_id !== 'string') {
            return state;
        }
        if (!state.byId || !(noteId in state.byId)) {
            return state;
        }
        const byId = { ...state.byId, [noteId]: note };
        const items = Array.isArray(state.items)
            ? state.items.map((item) => (item && item.entity_id === noteId ? note : item))
            : state.items;
        return { ...state, byId, items };
    },
});

const RELATIONSHIP_CHANGED_EVENTS = new Set([
    'networkle/relationships/created',
    'networkle/relationships/removed',
]);

/**
 * Карточка сущности (entity + relationships + related_entities + attachments):
 * связи и related нельзя смержить из исхода команды, поэтому после изменения
 * связей и обновления сущности фабрика перечитывает открытую карточку сама.
 */
export const entityCardOp = createAsyncOp({
    name: 'networkle/entity_card',
    latestResultOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/card_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/entities/:entity_id/card' },
    extraEffect: async (event, ctx) => {
        if (!RELATIONSHIP_CHANGED_EVENTS.has(event.type)) {
            return false;
        }
        rerunLastRequest(ctx, entityCardOp);
        return false;
    },
});

export const entityUpdateOp = createAsyncOp({
    name: 'networkle/entity_update',
    successToastKey: 'networkle:toast.entity.updated',
    errorToastKey: 'networkle:toast.entity.update_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/update_requested',
    restMirror: { method: 'PUT', path: '/networkle/api/v1/entities/:entity_id' },
    onSuccess: (ctx, result) => {
        rerunLastRequest(ctx, entityCardOp, {
            when: (request) => {
                if (!isPlainRecord(request) || !isPlainRecord(result)) {
                    return false;
                }
                return request.entity_id === result.entity_id;
            },
        });
    },
});

function _buildEntityQueryFilters(filters: Record<string, unknown>, dateField: string): Record<string, unknown> | null {
    const leaves: Record<string, unknown>[] = [];
    if (typeof filters.status === 'string' && filters.status.length > 0) {
        leaves.push({ field: 'status', op: '$eq', value: filters.status });
    }
    if (Array.isArray(filters.tags) && filters.tags.length > 0) {
        for (const tag of filters.tags) {
            if (typeof tag === 'string' && tag.length > 0) {
                leaves.push({ field: 'tags', op: '$contains', value: tag });
            }
        }
    }
    if (typeof filters.date_from === 'string' && filters.date_from.length > 0) {
        leaves.push({ field: dateField, op: '$gte', value: filters.date_from });
    }
    if (typeof filters.date_to === 'string' && filters.date_to.length > 0) {
        leaves.push({ field: dateField, op: '$lte', value: filters.date_to });
    }
    const [first, ...rest] = leaves;
    if (first === undefined) return null;
    return rest.length === 0 ? first : { $and: leaves };
}

export const entitiesListResource = createCursorList<EntityResponse>({
    name: 'networkle/entities_list',
    baseUrl: '/networkle/api/v1/entities/query',
    pageSize: 50,
    httpMethod: 'POST',
    restMirror: { method: 'POST', path: '/networkle/api/v1/entities/query' },
    buildQuery: (filters) => {
        if (!filters || typeof filters !== 'object') {
            throw new Error('entitiesListResource.buildQuery: filters required');
        }
        const body: Record<string, unknown> = {};
        if (typeof filters.namespace === 'string' && filters.namespace.length > 0) {
            body.namespace = filters.namespace;
        }
        if (typeof filters.entity_type === 'string' && filters.entity_type.length > 0) {
            body.entity_type = filters.entity_type;
        }
        if (typeof filters.entity_subtype === 'string' && filters.entity_subtype.length > 0) {
            body.entity_subtype = filters.entity_subtype;
        }
        if (typeof filters.q === 'string' && filters.q.length > 0) {
            body.query = filters.q;
        }
        if (typeof filters.search_mode === 'string' && filters.search_mode.length > 0) {
            body.search_mode = filters.search_mode;
        }
        const dsl = _buildEntityQueryFilters(filters, 'created_at');
        if (dsl !== null) body.filters = dsl;
        return body;
    },
    statusMap: {
        403: 'forbidden',
    },
    errorToastKey: 'networkle:toast.entities_list.failed',
    extraReducer: (state, event) => {
        const bulkDelete = opSucceededResult(event, entityBulkDeleteOp);
        if (bulkDelete !== null) {
            if (bulkDelete.deleted.length === 0) {
                return state;
            }
            const removed = new Set(bulkDelete.deleted);
            const items = state.items.filter((item) => !removed.has(item.entity_id));
            return { ...state, items };
        }
        const bulkUpdate = opSucceededResult(event, entityBulkUpdateOp);
        if (bulkUpdate !== null) {
            if (bulkUpdate.updated.length === 0) {
                return state;
            }
            const byId = new Map<string, EntityResponse>();
            for (const entity of bulkUpdate.updated) {
                byId.set(entity.entity_id, entity);
            }
            const status = state.filters.status;
            const items = state.items.map(item => byId.get(item.entity_id) ?? item);
            if (status) return { ...state, items: items.filter(item => item.status === status) };
            return { ...state, items };
        }
        const mergeResult = opSucceededResult(event, entityMergeOp);
        if (mergeResult !== null) {
            const survivor = mergeResult.entity;
            const survivorId = survivor.entity_id;
            const mergedFrom = mergeResult.merged_from_entity_id;
            const items: EntityResponse[] = [];
            let survivorSeen = false;
            for (const item of state.items) {
                if (item.entity_id === mergedFrom) {
                    continue;
                }
                if (item.entity_id === survivorId) {
                    items.push(survivor);
                    survivorSeen = true;
                    continue;
                }
                items.push(item);
            }
            if (!survivorSeen) {
                items.unshift(survivor);
            }
            return { ...state, items };
        }
        return state;
    },
});

export const entityMergeOp = createAsyncOp({
    name: 'networkle/entity_merge',
    successToastKey: 'networkle:toast.entity.merged',
    errorToastKey: 'networkle:toast.entity.merge_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/merge_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/entities/merge' },
});

export const entityBulkDeleteOp = createAsyncOp({
    name: 'networkle/entity_bulk_delete',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/bulk_delete_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/entities/bulk-delete' },
});

export const entityBulkUpdateOp = createAsyncOp({
    name: 'networkle/entity_bulk_update',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/bulk_update_requested',
    restMirror: { method: 'PUT', path: '/networkle/api/v1/entities/bulk' },
});

export const entitiesLookupOp = createAsyncOp({
    name: 'networkle/entities_lookup',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/query_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/entities/query' },
});

export const entitySearchOp = createAsyncOp({
    name: 'networkle/entity_search',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/query_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/entities/query' },
});

export const entityAggregateOp = createAsyncOp({
    name: 'networkle/entity_aggregate',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/aggregate_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/entities/aggregate' },
});

function _normalizeAttributes(raw: unknown): Record<string, unknown> {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
    const out: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(raw)) {
        if (typeof key !== 'string' || key.length === 0) continue;
        if (value === undefined) continue;
        if (typeof value === 'string' && value.trim().length === 0) continue;
        out[key] = value;
    }
    return out;
}

function _normalizeTags(raw: unknown): string[] {
    if (!Array.isArray(raw)) return [];
    return raw
        .map((item) => (typeof item === 'string' ? item.trim() : ''))
        .filter((item) => item.length > 0);
}

function _trimmedOrNull(raw: unknown): string | null {
    if (typeof raw !== 'string') return null;
    const value = raw.trim();
    return value.length === 0 ? null : value;
}

export const entityCreateForm = createForm({
    name: 'networkle/entity_create_form',
    submittingClearOnEventTypes: [
        entitiesResource.events.CREATED,
        entitiesResource.events.CREATE_FAILED,
    ],
    schema: {
        entity_type: {
            required: true,
            errorKey: 'entity_modal.err_type_required',
        },
        namespace: {
            required: true,
            pattern: namespaceNamePattern,
            errorKey: 'namespace_modal.err_name_invalid',
        },
        name: {
            required: true,
            maxLength: ENTITY_NAME_MAX,
            errorKey: 'entity_modal.err_name_required',
        },
        description: {
            maxLength: ENTITY_DESCRIPTION_MAX,
        },
        attributes: {},
        tags: {},
    },
    initial: {
        entity_type: '',
        namespace: '',
        name: '',
        description: '',
        attributes: {},
        tags: [],
    },
    submitEvent: entitiesResource.events.CREATE_REQUESTED,
    buildPayload: (draft) => ({
        entity_type: draft.entity_type,
        namespace: draft.namespace,
        name: typeof draft.name === 'string' ? draft.name.trim() : '',
        description: _trimmedOrNull(draft.description),
        attributes: _normalizeAttributes(draft.attributes),
        tags: _normalizeTags(draft.tags),
    }),
});

export const entityEditForm = createForm({
    name: 'networkle/entity_edit_form',
    submittingClearOnEventTypes: [entityUpdateOp.events.SUCCEEDED, entityUpdateOp.events.FAILED],
    schema: {
        entity_id: {
            required: true,
            errorKey: 'entity_modal.err_id_required',
        },
        entity_type: {
            required: true,
            errorKey: 'entity_modal.err_type_required',
        },
        entity_subtype: {},
        name: {
            required: true,
            maxLength: ENTITY_NAME_MAX,
            errorKey: 'entity_modal.err_name_required',
        },
        description: {
            maxLength: ENTITY_DESCRIPTION_MAX,
        },
        status: {},
        attributes: {},
        tags: {},
    },
    initial: {
        entity_id: '',
        entity_type: '',
        entity_subtype: '',
        name: '',
        description: '',
        status: '',
        attributes: {},
        tags: [],
    },
    submitEvent: entityUpdateOp.events.REQUESTED,
    buildPayload: (draft) => {
        const et = typeof draft.entity_type === 'string' ? draft.entity_type.trim() : '';
        if (et.length === 0) {
            throw new Error('entityEditForm.buildPayload: entity_type required');
        }
        const subRaw = typeof draft.entity_subtype === 'string' ? draft.entity_subtype.trim() : '';
        return {
            entity_id: draft.entity_id,
            name: typeof draft.name === 'string' ? draft.name.trim() : '',
            description: _trimmedOrNull(draft.description),
            status: typeof draft.status === 'string' && draft.status.length > 0 ? draft.status : null,
            attributes: _normalizeAttributes(draft.attributes),
            tags: _normalizeTags(draft.tags),
            entity_type: et,
            entity_subtype: subRaw.length > 0 ? subRaw : null,
        };
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/entities': typeof entitiesResource;
        'networkle/entity_card': typeof entityCardOp;
        'networkle/entity_update': typeof entityUpdateOp;
        'networkle/entities_list': typeof entitiesListResource;
        'networkle/entity_merge': typeof entityMergeOp;
        'networkle/entity_bulk_delete': typeof entityBulkDeleteOp;
        'networkle/entity_bulk_update': typeof entityBulkUpdateOp;
        'networkle/entities_lookup': typeof entitiesLookupOp;
        'networkle/entity_search': typeof entitySearchOp;
        'networkle/entity_aggregate': typeof entityAggregateOp;
        'networkle/entity_create_form': typeof entityCreateForm;
        'networkle/entity_edit_form': typeof entityEditForm;
    }
}
