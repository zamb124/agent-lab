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

export const memoryCatalogOp = createAsyncOp({
    name: 'crm/memory_catalog',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'crm/memory/catalog_requested',
    restMirror: { method: 'POST', path: '/crm/api/v1/memory/catalog' },
});

export const memoryPolicyOp = createAsyncOp({
    name: 'crm/memory_policy',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'crm/memory/policy_requested',
    restMirror: { method: 'POST', path: '/crm/api/v1/memory/policy' },
});

export const memoryPublishOp = createAsyncOp({
    name: 'crm/memory_publish',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'crm/memory/publish_requested',
    restMirror: { method: 'POST', path: '/crm/api/v1/memory/publish' },
});

export const memoryWithdrawOp = createAsyncOp({
    name: 'crm/memory_withdraw',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'crm/memory/withdraw_requested',
    restMirror: { method: 'POST', path: '/crm/api/v1/memory/withdraw' },
});

export const memoryReadOp = createAsyncOp({
    name: 'crm/memory_read',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 12_000,
    commandType: 'crm/memory/read_requested',
    restMirror: { method: 'POST', path: '/crm/api/v1/memory/read' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'crm/memory_catalog': typeof memoryCatalogOp;
        'crm/memory_policy': typeof memoryPolicyOp;
        'crm/memory_publish': typeof memoryPublishOp;
        'crm/memory_withdraw': typeof memoryWithdrawOp;
        'crm/memory_read': typeof memoryReadOp;
        'crm/recall_memory': typeof memoryRecallOp;
    }
}
