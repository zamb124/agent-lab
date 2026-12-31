import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { waitUntil } from '../helpers/render.js';
import type { SyncMessagesStoreSlice } from '../../../../apps/sync/ui/events/sync.types.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import syncRu from '../../../../core/i18n/translations/ru/sync.json' with { type: 'json' };

export function seedSyncTranslations(locale: 'ru' | 'en' = 'en') {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations[locale];
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale, bundle: { ...previous, sync: locale === 'ru' ? syncRu : syncEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale, default_namespace: 'sync' },
        { source: 'system' },
    );
}

export const messages = () => (getPlatformBus().getState().syncMessagesStore as SyncMessagesStoreSlice).byChannelId;

export async function seedHistory(channel_id: string, result: Record<string, unknown>) {
    const request = platformWs.request;
    try {
        platformWs.request = async ({type}) => {
            if (type !== 'sync/messages/list_requested') throw new Error(type);
            return result;
        };
        const event = getPlatformBus().dispatch('sync/messages/requested', {channel_id, limit: 50});
        if (!event) throw new Error('Missing history request');
        await waitUntil(() => messages()[channel_id]?.loadedId === event.id);
    } finally {
        platformWs.request = request;
    }
}
