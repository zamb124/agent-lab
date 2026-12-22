/**
 * Relationships — связи между сущностями.
 *
 * Backend (`/networkle/api/v1/relationships`):
 *   GET    /                    → CursorPage[Relationship]  (HTTP cursor-list)
 *   GET    /{relationship_id}   → Relationship
 *   POST   /                    → Relationship
 *   DELETE /{relationship_id}   → 204
 *   GET    /path/               → ShortestPathResponse              (graph.resource)
 */

import {
    createResourceCollection,
    createCursorList,
} from '@platform/lib/events/index.js';

export const relationshipsResource = createResourceCollection({
    name: 'networkle/relationships',
    baseUrl: '/networkle/api/v1/relationships',
    idField: 'relationship_id',
    operations: ['get', 'create', 'remove'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    toastKeys: {
        create: 'networkle:toast.relationship.created',
        create_error: 'networkle:toast.relationship.create_failed',
        remove: 'networkle:toast.relationship.removed',
        remove_error: 'networkle:toast.relationship.remove_failed',
    },
});

export const relationshipsListResource = createCursorList({
    name: 'networkle/relationships_list',
    baseUrl: '/networkle/api/v1/relationships',
    pageSize: 50,
    buildQuery: (filters) => {
        if (!filters || typeof filters !== 'object') {
            throw new Error('relationshipsListResource.buildQuery: filters required');
        }
        const query: Record<string, unknown> = {};
        if (typeof filters.namespace === 'string' && filters.namespace.length > 0) {
            query.namespace = filters.namespace;
        }
        if (typeof filters.entity_id === 'string' && filters.entity_id.length > 0) {
            query.entity_id = filters.entity_id;
        }
        return query;
    },
    errorToastKey: 'networkle:toast.relationships_list.failed',
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/relationships': typeof relationshipsResource;
        'networkle/relationships_list': typeof relationshipsListResource;
    }
}
