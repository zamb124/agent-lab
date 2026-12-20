/**
 * Presence Sync — typing-индикатор.
 *
 * Чистый `createSlice` без HTTP/WS: состояние derived из push
 * `sync/channel/typing` (через `extraReducer`).
 *
 * Online/last_seen — поля `CompanyMemberRead` фабрики `sync/company_members`.
 *
 * Локальный action `pruneTyping` используется TTL-таймером, чтобы убрать
 * устаревшие typing-записи (>= TYPING_TTL_MS).
 *
 * `notifyTyping`-команда (отправка факта набора в backend) — отдельная
 * `sync/channel_typing` фабрика в `channels.resource.js` с
 * `transport: 'ws'` + `commandType: 'sync/channels/typing_requested'`.
 */

import { createSlice } from '@platform/lib/events/index.js';
import { isPlatformEventType } from '@platform/lib/events/payload.js';
import { TYPING_TTL_MS } from '../../_helpers/sync-typing.js';
import type { SyncPresenceSlice } from '../sync.types.js';

type TypingPeers = SyncPresenceSlice['typingByChannel'][string];
const emptyPresence: SyncPresenceSlice = { typingByChannel: Object.freeze({}), nextPruneAt: null };

export const presenceResource = createSlice({
    name: 'sync/presence',
    extraInitial: emptyPresence,
    actions: { pruneTyping: 'typing_prune' },
    extraReducer: (state: SyncPresenceSlice, event) => {
        if (event.type === 'sync/context/company_cleared') return emptyPresence;
        if (isPlatformEventType(event, 'sync/channel/typing')) {
            const { channel_id: channelId, user, thread_id, typing } = event.payload;
            const userId = user.user_id;
            if (typeof userId !== 'string' || !userId) return state;
            const current = state.typingByChannel[channelId];
            if (!typing && !current?.[userId]) return state;
            const channels = { ...state.typingByChannel };
            const peers = { ...current };
            if (typing) {
                const ts = Date.now();
                peers[userId] = { thread_id: typeof thread_id === 'string' ? thread_id : null, ts };
                channels[channelId] = Object.freeze(peers);
                // Renewing one peer must never defer another peer's expiry.
                return { typingByChannel: Object.freeze(channels), nextPruneAt: state.nextPruneAt ?? ts + TYPING_TTL_MS };
            }
            delete peers[userId];
            if (Object.keys(peers).length) channels[channelId] = Object.freeze(peers);
            else delete channels[channelId];
            if (!Object.keys(channels).length) return emptyPresence;
            return { ...state, typingByChannel: Object.freeze(channels) };
        }
        if (event.type !== 'sync/presence/typing_prune' || state.nextPruneAt === null) return state;
        const now = Date.now();
        const channels: Record<string, TypingPeers> = {};
        let nextPruneAt: number | null = null;
        for (const [id, peers] of Object.entries(state.typingByChannel)) {
            const active = Object.entries(peers).filter(([, entry]) => {
                const expires = entry.ts + TYPING_TTL_MS;
                if (expires <= now) return false;
                if (nextPruneAt === null || expires < nextPruneAt) nextPruneAt = expires;
                return true;
            });
            if (active.length) channels[id] = Object.freeze(Object.fromEntries(active));
        }
        return { typingByChannel: Object.freeze(channels), nextPruneAt };
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'sync/presence': typeof presenceResource;
    }
}
