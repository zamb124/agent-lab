import { describe, expect, it } from 'vitest';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { createSyncPersistEffect } from '../../../apps/sync/ui/events/sync-persist.effect.js';
import { buildCtx, testEvent, type DispatchedRecord } from '../helpers/bus-fixtures.js';

const key = platformStorageKey('sync', 'chat.selected_channel_id');

function setup() {
    const effect = createSyncPersistEffect();
    const events: DispatchedRecord[] = [];
    const ctx = buildCtx(() => ({}), events);
    return {
        events,
        send: (type: string, payload: unknown = null) => effect(testEvent(type, payload), ctx),
    };
}

describe('Sync chat navigation storage', () => {
    it('loads the selected channel once and keeps the support folder local to this session', () => {
        const { send, events } = setup();
        send(CoreEvents.AUTH_LOGIN_SUCCEEDED);
        send(CoreEvents.AUTH_USER_LOADED);
        send('sync/chat_ui/support_chats_toggled');
        expect(events).toHaveLength(1);
        expect(events[0]).toMatchObject({type: CoreEvents.STORAGE_LOAD_REQUESTED, payload: {key}});
    });

    it('restores a valid channel without changing folder visibility', () => {
        const { send, events } = setup();
        send(CoreEvents.STORAGE_LOADED, null);
        send(CoreEvents.STORAGE_LOADED, {key: 'unrelated', value: 'other'});
        for (const value of [null, '', true, {support: true}, 'support-north']) {
            send(CoreEvents.STORAGE_LOADED, {key, value});
        }
        expect(events).toEqual([{
            type: 'sync/channels/channel_selected', payload: {channelId: 'support-north'}, meta: {source: 'storage'},
        }]);
    });

    it('saves channel selection and clears it when leaving the channel or switching companies', () => {
        const { send, events } = setup();
        send('sync/channels/channel_selected', {channelId: 'north'});
        send('sync/channels/channel_selected', null);
        send('sync/channels/channel_selected', {channelId: 'south'});
        send(CoreEvents.AUTH_COMPANY_SWITCHED);
        expect(events.map(({type, payload}) => [type, payload])).toEqual(
            ['north', null, 'south', null].map(value => [CoreEvents.STORAGE_PERSIST_REQUESTED, {key, value}]),
        );
    });
});
