/**
 * Namespace summary — агрегаты для дашборда NETWORKLE.
 *
 * Backend (`/networkle/api/v1/namespaces`):
 *   GET /lara-summary → LaraNamespaceSummaryResponse
 */

import { createAsyncOp } from '@platform/lib/events/index.js';

export const laraSummaryOp = createAsyncOp({
    name: 'networkle/lara_summary',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 8_000,
    commandType: 'networkle/namespaces/lara_summary_requested',
    restMirror: { method: 'GET', path: '/networkle/api/v1/namespaces/lara-summary' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'networkle/lara_summary': typeof laraSummaryOp;
    }
}
