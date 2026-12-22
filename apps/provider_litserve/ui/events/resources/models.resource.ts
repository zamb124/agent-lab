/**
 * Ресурс Linnex Local Models: реестр моделей.
 *
 * CRUD по `/litserve/api/models` + отдельная операция retry для повторного
 * скачивания весов. Модель содержит поля model_id, kind, hf_model_id,
 * api_model_id, status, error, created_at, updated_at — всё нормализуется
 * через mapItem.
 */

import { createResourceCollection, createAsyncOp } from '@platform/lib/events/index.js';
import type { ResourceItem } from '@platform/lib/events/factories/resource-collection.js';
import { httpRequest } from '@platform/lib/events/http.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

function _normalizeModel(raw: ResourceItem): ResourceItem {
    if (!raw || typeof raw !== 'object') {
        throw new Error('linnex_local_models/models: model item must be object');
    }
    if (typeof raw.model_id !== 'string' || raw.model_id.length === 0) {
        throw new Error('linnex_local_models/models: model_id required');
    }
    return {
        model_id: raw.model_id,
        kind: typeof raw.kind === 'string' ? raw.kind : '',
        hf_model_id: typeof raw.hf_model_id === 'string' ? raw.hf_model_id : '',
        api_model_id: typeof raw.api_model_id === 'string' ? raw.api_model_id : '',
        status: typeof raw.status === 'string' ? raw.status : 'pending',
        error: typeof raw.error === 'string' ? raw.error : null,
        created_at: typeof raw.created_at === 'string' ? raw.created_at : '',
        updated_at: typeof raw.updated_at === 'string' ? raw.updated_at : '',
    };
}

export const linnexLocalModelsResource = createResourceCollection({
    name: 'linnex_local_models/models',
    baseUrl: '/litserve/api/models',
    idField: 'model_id',
    operations: ['list', 'create', 'remove'],
    toastKeys: {
        create: 'litserve:toast.model_created',
        create_error: 'litserve:toast.model_create_error',
        remove: 'litserve:toast.model_removed',
        remove_error: 'litserve:toast.model_remove_error',
    },
    mapItem: _normalizeModel,
});

export const linnexLocalModelRetryOp = createAsyncOp({
    name: 'linnex_local_models/model_retry',
    successToastKey: 'litserve:toast.model_retry_started',
    errorToastKey: 'litserve:toast.model_retry_error',
    restMirror: { method: 'POST', path: '/litserve/api/models/:model_id/retry' },
    request: async ({ payload }) => {
        if (!isPlainRecord(payload)) {
            throw new Error('linnex_local_models/model_retry: payload.model_id required');
        }
        const modelId = payload.model_id;
        if (typeof modelId !== 'string' || modelId.length === 0) {
            throw new Error('linnex_local_models/model_retry: payload.model_id required');
        }
        return httpRequest({
            method: 'POST',
            url: `/litserve/api/models/${encodeURIComponent(modelId)}/retry`,
        });
    },
    onSuccess: (ctx, _result, event) => {
        ctx.dispatch(linnexLocalModelsResource.events.LIST_REQUESTED, null, { causation_id: event.id });
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'linnex_local_models/models': typeof linnexLocalModelsResource;
        'linnex_local_models/model_retry': typeof linnexLocalModelRetryOp;
    }
}
