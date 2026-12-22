/**
 * Namespace Templates — шаблоны namespace со схемой entity-types.
 *
 * Backend (`/networkle/api/v1/namespaces/templates`):
 *   GET    /                                → OffsetPage[NamespaceTemplateResponse]
 *   GET    /schema/options                  → NamespaceTemplateSchemaOptionsResponse
 *   POST   /                                → NamespaceTemplateResponse
 *   GET    /{template_id}                   → NamespaceTemplateDetailsResponse
 *   PUT    /{template_id}                   → NamespaceTemplateResponse
 *   DELETE /{template_id}                   → 204
 *   POST   /{template_id}/types             → NamespaceTemplateTypeResponse
 *   DELETE /{template_id}/types/{type_id}   → 204
 *
 * `update` идёт отдельным `templateUpdateOp` (PUT) — createResourceCollection
 * шлёт PATCH, который NETWORKLE не принимает.
 */

import {
    createResourceCollection,
    createAsyncOp,
    upsertItem,
} from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

const TEMPLATE_UPDATE_SUCCEEDED = 'networkle/template_update/succeeded';

export const templatesResource = createResourceCollection({
    name: 'networkle/templates',
    baseUrl: '/networkle/api/v1/namespaces/templates',
    idField: 'template_id',
    operations: ['list', 'get', 'create', 'remove'],
    transport: 'ws',
    wsTimeoutMs: 8_000,
    listQuery: () => ({ limit: 200, offset: 0 }),
    toastKeys: {
        create: 'networkle:toast.template.created',
        remove: 'networkle:toast.template.removed',
    },
    extraReducer: (state, event) => {
        if (event.type !== TEMPLATE_UPDATE_SUCCEEDED) {
            return state;
        }
        if (!isPlainRecord(event.payload)) {
            throw new Error('networkle/templates: update payload must be an object');
        }
        const template = event.payload.result;
        if (!isPlainRecord(template) || typeof template.template_id !== 'string') {
            return state;
        }
        return upsertItem(state, template, 'template_id');
    },
});

export const templateUpdateOp = createAsyncOp({
    name: 'networkle/template_update',
    successToastKey: 'networkle:toast.template.updated',
    errorToastKey: 'networkle:toast.template.update_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/templates/update_requested',
    restMirror: { method: 'PUT', path: '/networkle/api/v1/namespaces/templates/:template_id' },
});

export const templateSchemaOptionsOp = createAsyncOp({
    name: 'networkle/template_schema_options',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/templates/schema_options_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/namespaces/templates/schema/options' },
});

export const templateTypeUpsertOp = createAsyncOp({
    name: 'networkle/template_type_upsert',
    successToastKey: 'networkle:toast.template_type.upserted',
    errorToastKey: 'networkle:toast.template_type.upsert_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/templates/type_upsert_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/namespaces/templates/:template_id/types' },
});

export const templateTypeDeleteOp = createAsyncOp({
    name: 'networkle/template_type_delete',
    successToastKey: 'networkle:toast.template_type.removed',
    errorToastKey: 'networkle:toast.template_type.remove_failed',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/templates/type_remove_requested',
    restMirror: { method: 'DELETE', path: '/networkle/api/v1/namespaces/templates/:template_id/types/:type_id' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/templates': typeof templatesResource;
        'networkle/template_update': typeof templateUpdateOp;
        'networkle/template_schema_options': typeof templateSchemaOptionsOp;
        'networkle/template_type_upsert': typeof templateTypeUpsertOp;
        'networkle/template_type_delete': typeof templateTypeDeleteOp;
    }
}
