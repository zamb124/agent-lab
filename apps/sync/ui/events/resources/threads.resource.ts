/**
 * Треды Sync — треды канала.
 *
 * REST-зеркало: `apps/sync/api/threads.py`. WS-команда `sync/threads/create_requested`
 * → handler `threads.create`.
 *
 * Slice добавляет UI-состояние `selectedThreadId` (открытый thread-drawer) и
 * `byChannelId` (сводка тредов по каналу).
 *
 * UI-действия: openThread(threadId), closeThread().
 */

import { createResourceCollection } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import type { SyncThreadsSlice } from '../sync.types.js';


export const threadsResource = createResourceCollection({
    name: 'sync/threads',
    baseUrl: '/sync/api/v1/threads',
    idField: 'thread_id',
    operations: ['list', 'get', 'create'],
    transport: 'ws',
    wsTimeoutMs: 5_000,
    toastKeys: {
        create: 'sync:threads.toast_created',
        create_error: 'sync:threads.err_create',
    },
    listQuery: ({ channel_id }) => ({ channel_id }),
    extraInitial: {
        selectedThreadId: null,
        selectedReplyId: null,
        byChannelId: Object.freeze({}),
    },
    extraEvents: {
        OPEN_REQUESTED: 'open_requested',
        CLOSED: 'drawer_closed',
    },
    actions: {
        openThread: 'open_requested',
        closeThread: 'drawer_closed',
    },
    extraEffect(event, ctx, events) {
        if (event.type !== events.CREATED) return false;
        const item = isPlainRecord(event.payload) ? event.payload.item : null;
        const state = ctx.getState();
        const channels = isPlainRecord(state) ? state.syncChannels : null;
        if (isPlainRecord(item) && typeof item.thread_id === 'string' && typeof item.channel_id === 'string'
            && isPlainRecord(channels) && channels.selectedChannelId === item.channel_id) {
            ctx.dispatch('sync/threads/open_requested', {threadId: item.thread_id}, {causation_id: event.id});
        }
        return true;
    },
    extraReducer: (state: SyncThreadsSlice, event, events) => {
        switch (event.type) {
            case 'sync/context/channel_revoked': {
                const row = event.payload;
                if (!isPlainRecord(row) || typeof row.channel_id !== 'string') return state;
                const byChannelId = {...state.byChannelId};
                delete byChannelId[row.channel_id];
                const items = state.items.filter(thread => thread.channel_id !== row.channel_id);
                const byId = Object.fromEntries(Object.entries(state.byId).filter(([, t]) => t.channel_id !== row.channel_id));
                return {...state, byChannelId, items, byId, ...(row.active ? {selectedThreadId: null, selectedReplyId: null} : {})};
            }
            case 'sync/context/company_cleared': {
                return {
                    ...state,
                    items: Object.freeze([]),
                    byId: Object.freeze({}),
                    loading: false,
                    error: null,
                    busyIds: Object.freeze({}),
                    lastError: Object.freeze({}),
                    selectedThreadId: null,
                    selectedReplyId: null,
                    byChannelId: Object.freeze({}),
                };
            }
            case events.CREATED:
            case 'sync/thread/created': {
                const payload = event.payload;
                const rawItem = event.type === events.CREATED
                    ? (isPlainRecord(payload) ? payload.item : null)
                    : payload;
                if (!isPlainRecord(rawItem) || typeof rawItem.thread_id !== 'string') return state;
                const threadId = rawItem.thread_id;
                const hasItem = state.items.some((row) => row.thread_id === threadId);
                const next: SyncThreadsSlice = {
                    ...state,
                    items: hasItem ? state.items : Object.freeze([...state.items, rawItem]),
                    byChannelId: state.byChannelId,
                };
                const channelId = rawItem.channel_id;
                if (typeof channelId === 'string') {
                    const existing = state.byChannelId[channelId];
                    if (existing !== undefined && !Array.isArray(existing)) {
                        throw new Error('sync/threads: channel threads must be an array');
                    }
                    const cur = Array.isArray(existing) ? existing : [];
                    const hasInChannel = cur.some((row) => row.thread_id === threadId);
                    next.byChannelId = Object.freeze({
                        ...state.byChannelId,
                        [channelId]: hasInChannel ? cur : Object.freeze([...cur, rawItem]),
                    });
                }
                return next;
            }
            case 'sync/threads/open_requested': {
                const p = event.payload;
                if (!isPlainRecord(p) || typeof p.threadId !== 'string') return state;
                return { ...state, selectedThreadId: p.threadId, selectedReplyId: typeof p.messageId === 'string' ? p.messageId : null };
            }
            case 'sync/channels/channel_selected':
            case 'sync/threads/drawer_closed':
                return { ...state, selectedThreadId: null, selectedReplyId: null };
            default:
                return state;
        }
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'sync/threads': typeof threadsResource;
    }
}
