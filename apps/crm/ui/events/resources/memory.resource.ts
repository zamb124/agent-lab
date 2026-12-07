/**
 * Память агента — recall банка NetWorkle.
 *
 * Backend (`/crm/api/v1/memory`):
 *   POST /recall → MemoryRecallResponse (items с каналами находки match_types,
 *   fusion score, цитатами источников и миссией пространства).
 *
 * Отладчик в редакторе агента вызывает тот же op, что runtime агента, —
 * разработчик видит ровно ту память, которую агент получит в контексте.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';

export const memoryRecallOp = createAsyncOp({
    name: 'crm/recall_memory',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'crm/memory/recall_requested',
    restMirror: { method: 'POST', path: '/crm/api/v1/memory/recall' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'crm/recall_memory': typeof memoryRecallOp;
    }
}
