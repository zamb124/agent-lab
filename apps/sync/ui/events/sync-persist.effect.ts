/** В хранилище Sync остаётся только выбранный канал. Раскрытие папки действует до смены компании или перезагрузки. */
import { CoreEvents } from '@platform/lib/events/index.js';
import type { EffectCtx, PlatformEvent } from '@platform/lib/events/contract.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';

const key = platformStorageKey('sync', 'chat.selected_channel_id');

export function createSyncPersistEffect() {
    let bootstrapDispatched = false;
    return function syncPersistEffect(event: PlatformEvent, ctx: EffectCtx) {
        if (event.type === CoreEvents.AUTH_USER_LOADED || event.type === CoreEvents.AUTH_LOGIN_SUCCEEDED) {
            if (bootstrapDispatched) return;
            bootstrapDispatched = true;
            ctx.dispatch(CoreEvents.STORAGE_LOAD_REQUESTED, { key }, { source: 'system' });
            return;
        }

        if (event.type === CoreEvents.AUTH_COMPANY_SWITCHED) {
            ctx.dispatch(
                CoreEvents.STORAGE_PERSIST_REQUESTED,
                { key, value: null },
                { source: 'system', causation_id: event.id },
            );
            return;
        }

        if (event.type === CoreEvents.STORAGE_LOADED) {
            if (!isPlainRecord(event.payload) || event.payload.key !== key) return;
            const channelId = event.payload.value;
            if (typeof channelId === 'string' && channelId) {
                ctx.dispatch('sync/channels/channel_selected', { channelId }, { source: 'storage' });
            }
            return;
        }

        if (event.type !== 'sync/channels/channel_selected') return;
        const id = isPlainRecord(event.payload) ? event.payload.channelId : null;
        const value = typeof id === 'string' && id ? id : null;
        ctx.dispatch(CoreEvents.STORAGE_PERSIST_REQUESTED, { key, value }, { source: 'system' });
    };
}
