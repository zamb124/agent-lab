/**
 * Graph — граф влияния, связей и кратчайших путей между сущностями.
 *
 * Бэкенд (`/networkle/api/v1`):
 *   GET  /entities/person-entity/self           → EntityResponse
 *   POST /entities/overview-graph               → InfluenceGraphResponse
 *   GET  /entities/{entity_id}/influence-graph  → InfluenceGraphResponse
 *   GET  /entities/{entity_id}/related          → RelatedEntitiesResponse
 *   GET  /entities/{entity_id}/relationships    → NetworkleEntityRelationshipsResponse
 *   GET  /relationships/path/                   → ShortestPathResponse
 *   GET  /entities/timeline/bounds              → EntityTimelineBoundsResponse
 *
 * Payload = Pydantic snake_case. `relationship_types` — list[str].
 * Путь — `source_entity_id` / `target_entity_id`.
 */

import { createAsyncOp, rerunLastRequest } from '@platform/lib/events/index.js';

const ENTITY_MERGE_SUCCEEDED = 'networkle/entity_merge/succeeded';

export const personEntitySelfOp = createAsyncOp({
    name: 'networkle/person_entity_self',
    readOnly: false, // GET can provision a person and their membership.
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/person_self_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/entities/person-entity/self' },
});

export const overviewGraphOp = createAsyncOp({
    name: 'networkle/overview_graph',
    readOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/overview_graph_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/entities/overview-graph' },
});

export const influenceGraphOp = createAsyncOp({
    name: 'networkle/influence_graph',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/influence_graph_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/entities/:entity_id/influence-graph' },
});

export const relatedEntitiesOp = createAsyncOp({
    name: 'networkle/related_entities',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/related_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/entities/:entity_id/related' },
});

export const entityRelationshipsOp = createAsyncOp({
    name: 'networkle/entity_relationships',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/relationships_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/entities/:entity_id/relationships' },
});

export const shortestPathOp = createAsyncOp({
    name: 'networkle/shortest_path',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/relationships/path_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/relationships/path/' },
});

export const exclusiveRelatedOp = createAsyncOp({
    name: 'networkle/exclusive_related',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/exclusive_related_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/entities/:entity_id/exclusive-related' },
});

/**
 * Границы таймлайна — корень цепочки загрузки графа (bounds → overview/influence).
 * Merge сущностей меняет топологию рёбер, граф не patchable: фабрика перезапускает
 * цепочку с последнего запроса, если граф уже открывали.
 */
export const timelineBoundsOp = createAsyncOp({
    name: 'networkle/timeline_bounds',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/entities/timeline_bounds_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/entities/timeline/bounds' },
    extraEffect: async (event, ctx) => {
        if (event.type === ENTITY_MERGE_SUCCEEDED) {
            rerunLastRequest(ctx, timelineBoundsOp);
        }
        return false;
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/person_entity_self': typeof personEntitySelfOp;
        'networkle/overview_graph': typeof overviewGraphOp;
        'networkle/influence_graph': typeof influenceGraphOp;
        'networkle/related_entities': typeof relatedEntitiesOp;
        'networkle/entity_relationships': typeof entityRelationshipsOp;
        'networkle/shortest_path': typeof shortestPathOp;
        'networkle/exclusive_related': typeof exclusiveRelatedOp;
        'networkle/timeline_bounds': typeof timelineBoundsOp;
    }
}
