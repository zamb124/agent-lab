/**
 * Sync — support-канал компании: ленивый resolve для shell-меню (sync.mdc).
 *
 * Команда исполняется на sync-сервисе; фабрика живёт в core, потому что
 * потребитель — platform-user меню во всех shell (паттерн geo-ресурсов).
 */

import { createAsyncOp } from '@platform/lib/events/index.js';

export interface SyncSupportResolveResponse {
    channel_id: string;
}

export const syncSupportResolveOp = createAsyncOp<SyncSupportResolveResponse>({
    name: 'sync/support_resolve',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 10_000,
    commandType: 'sync/support/resolve_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/support/resolve' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'sync/support_resolve': typeof syncSupportResolveOp;
    }
}
