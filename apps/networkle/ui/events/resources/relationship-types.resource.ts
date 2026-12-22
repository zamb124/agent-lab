/**
 * Relationship Types — типы связей между сущностями.
 *
 * Backend (`/networkle/api/v1/relationships/types`):
 *   GET  /  → OffsetPage[RelationshipType]
 *   POST /  → RelationshipType
 */

import { createResourceCollection } from '@platform/lib/events/index.js';

export const relationshipTypesResource = createResourceCollection({
    name: 'networkle/relationship_types',
    baseUrl: '/networkle/api/v1/relationships/types/',
    idField: 'type_id',
    operations: ['list', 'create'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    listQuery: () => ({ limit: 200, offset: 0 }),
    toastKeys: {
        create: 'networkle:toast.relationship_type.created',
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/relationship_types': typeof relationshipTypesResource;
    }
}
