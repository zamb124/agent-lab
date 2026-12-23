/**
 * Ресурс Linnex Local Models: реестр моделей.
 *
 * CRUD по `/frontend/api/ai-router/models` + отдельная операция retry для повторного
 * скачивания весов. Модель содержит поля model_id, kind, hf_model_id,
 * api_model_id, status, error, created_at, updated_at — проверяются
 * через mapItem.
 */

import { createResourceCollection, createAsyncOp } from '@platform/lib/events/index.js';
import type { ResourceItem } from '@platform/lib/events/factories/resource-collection.js';

function validateModel(raw: ResourceItem): ResourceItem {
    if (!raw || typeof raw !== 'object') {
        throw new Error('frontend/local_models: model item must be object');
    }
    for (const field of ['model_id', 'kind', 'hf_model_id', 'api_model_id', 'status', 'created_at', 'updated_at']) {
        const value = raw[field];
        if (typeof value !== 'string' || !value.trim()) {
            throw new Error(`frontend/local_models: ${field} required`);
        }
    }
    return raw;
}

export const linnexLocalModelsResource = createResourceCollection({
    name: 'frontend/local_models',
    baseUrl: '/frontend/api/ai-router/models',
    idField: 'model_id',
    listQuery: () => ({}),
    transport: 'ws',
    wsTimeoutMs: 8_000,
    operations: ['list', 'create', 'remove'],
    toastKeys: {
        create: 'inference:toast.model_created',
        create_error: 'inference:toast.model_create_error',
        remove: 'inference:toast.model_removed',
        remove_error: 'inference:toast.model_remove_error',
    },
    mapItem: validateModel,
});

export const linnexLocalModelRetryOp = createAsyncOp({
    name: 'frontend/local_model_retry',
    successToastKey: 'inference:toast.model_retry_started',
    errorToastKey: 'inference:toast.model_retry_error',
    restMirror: { method: 'POST', path: '/frontend/api/ai-router/models/:model_id/retry' },
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'frontend/local_models/retry_requested',
    onSuccess: (ctx, _result, event) => {
        ctx.dispatch(linnexLocalModelsResource.events.LIST_REQUESTED, null, { causation_id: event.id });
    },
});

export const linnexLocalModelCancelOp = createAsyncOp({
    name: 'frontend/local_model_cancel',
    successToastKey: 'inference:toast.cancelled',
    errorToastKey: 'inference:toast.cancel_error',
    restMirror: { method: 'POST', path: '/frontend/api/ai-router/models/:model_id/replacements/:candidate_id/cancel' },
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'frontend/local_models/cancel_requested',
    onSuccess: (ctx, _result, event) => {
        ctx.dispatch(linnexLocalModelsResource.events.LIST_REQUESTED, null, { causation_id: event.id });
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'frontend/local_models': typeof linnexLocalModelsResource;
        'frontend/local_model_cancel': typeof linnexLocalModelCancelOp;
        'frontend/local_model_retry': typeof linnexLocalModelRetryOp;
    }
}
