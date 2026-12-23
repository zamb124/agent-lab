/**
 * Models — capability-specific список доступных LLM-моделей (по провайдеру).
 * REST: `apps/flows/src/api/v1/registry.py` (`/api/v1/registry/models/values`).
 */

import { catalogOption } from '@platform/lib/components/llm/model-choice.js';
import { createAsyncOp } from '@platform/lib/events/index.js';
import { reduceCatalog } from '../llm-catalog.js';

export const modelsListOp = createAsyncOp({
    name: 'flows/models_list',
    silent: true,
    extraInitial: { byQuery: {} },
    extraReducer: reduceCatalog(catalogOption),
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'flows/registry/models_list_requested',
    restMirror: { method: 'GET', path: '/flows/api/v1/registry/models/values' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'flows/models_list': typeof modelsListOp;
    }
}
