/**
 * Память агента — recall банка NetWorkle.
 *
 * Backend (`/networkle/api/v1/memory`):
 *   POST /recall → MemoryRecallResponse (items с каналами находки match_types,
 *   fusion score, цитатами источников и миссией пространства).
 *
 * Отладчик в редакторе агента вызывает тот же op, что runtime агента, —
 * разработчик видит ровно ту память, которую агент получит в контексте.
 */

import { createAsyncOp } from '@platform/lib/events/index.js';

export const memoryRecallOp = createAsyncOp({
    name: 'networkle/recall_memory',
    readOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'networkle/memory/recall_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/memory/recall' },
});

export const memoryCatalogOp = createAsyncOp({
    name: 'networkle/memory_catalog',
    readOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'networkle/memory/catalog_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/memory/catalog' },
});

export const memoryPolicyOp = createAsyncOp({
    name: 'networkle/memory_policy',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'networkle/memory/policy_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/memory/policy' },
});

export const memoryPublishOp = createAsyncOp({
    name: 'networkle/memory_publish',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'networkle/memory/publish_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/memory/publish' },
});

export const memoryWithdrawOp = createAsyncOp({
    name: 'networkle/memory_withdraw',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'networkle/memory/withdraw_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/memory/withdraw' },
});

export const memoryReadOp = createAsyncOp({
    name: 'networkle/memory_read',
    readOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'networkle/memory/read_requested',
    restMirror: { method: 'POST', path: '/networkle/api/v1/memory/read' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/memory_catalog': typeof memoryCatalogOp;
        'networkle/memory_policy': typeof memoryPolicyOp;
        'networkle/memory_publish': typeof memoryPublishOp;
        'networkle/memory_withdraw': typeof memoryWithdrawOp;
        'networkle/memory_read': typeof memoryReadOp;
        'networkle/recall_memory': typeof memoryRecallOp;
    }
}
