/** Команды поддержки принадлежат Sync. */
import type { ChannelRead, QuestionResults, SupportChangedPayload, SupportDeskRead, SupportPreviewsRead } from '@platform/lib/events/wire/sync.gen.js';
import { createAsyncOp } from '@platform/lib/events/index.js';

export const syncSupportResolveOp = createAsyncOp<ChannelRead>({
    name: 'sync/support_resolve',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 10_000,
    commandType: 'sync/support/resolve_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/support/resolve' },
});

export const syncSupportSearchOp = createAsyncOp<QuestionResults>({
    name: 'sync/support_search',
    readOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'sync/support/search_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/support/search' },
});

export const syncSupportConfirmOp = createAsyncOp<SupportChangedPayload>({
    name: 'sync/support_confirm',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 15_000,
    commandType: 'sync/support/confirm_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/support/confirm' },
});

export const syncSupportDeskOp = createAsyncOp<SupportDeskRead>({
    name: 'sync/support_desk',
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 10_000,
    commandType: 'sync/support/desk_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/support/desk' },
});

export const syncSupportPreviewsOp = createAsyncOp<SupportPreviewsRead>({
    name: 'sync/support_previews',
    readOnly: true,
    silent: true,
    transport: 'ws',
    wsTimeoutMs: 10_000,
    commandType: 'sync/support/previews_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/support/previews' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'sync/support_search': typeof syncSupportSearchOp;
        'sync/support_confirm': typeof syncSupportConfirmOp;
        'sync/support_desk': typeof syncSupportDeskOp;
        'sync/support_previews': typeof syncSupportPreviewsOp;
        'sync/support_resolve': typeof syncSupportResolveOp;
    }
}
