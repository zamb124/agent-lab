/**
 * Каналы Sync — каналы (direct/group/topic).
 *
 * Базовая фабрика — CRUD через WS. Дополнительные операции (mark_read,
 * typing, addMember, notifications, members list) — отдельные `createAsyncOp`
 * с restMirror на соответствующие REST-эндпоинты `apps/sync/api/channels.py`.
 *
 * Push-события: 'sync/channel/created', 'sync/channel/updated',
 * 'sync/channel/read_updated', 'sync/channel/member_added',
 * 'sync/channel/pins_changed' — обрабатываются в extraReducer.
 */

import { FILES_EVENTS } from '@platform/lib/events/reducers/files.js';
import { isSupportAccessChange } from '@platform/lib/utils/work-item-state.js';
import { syncDirectOp } from '@platform/lib/events/resources/sync-direct.resource.js';
import { syncFileScope } from '../../_helpers/sync-file-access.js';
import { covers, viewerPosition } from '../../_helpers/read-position.js';
import { createAsyncOp, createResourceCollection, reloadLastList } from '@platform/lib/events/index.js';
import type { EffectCtx } from '@platform/lib/events/contract.js';
import type { ResourceItem } from '@platform/lib/events/factories/resource-collection.js';
import type { SyncChannelsSlice } from '../sync.types.js';
import { isPlainRecord, isPlatformEventType } from '@platform/lib/events/payload.js';
import type { ChannelRead } from '@platform/lib/events/wire/sync.gen.js';

function eventRecord(payload: unknown): Record<string, unknown> | null {
    return isPlainRecord(payload) ? payload : null;
}

function isChannelRead(value: unknown): value is ChannelRead {
    return isPlainRecord(value)
        && typeof value.channel_id === 'string'
        && typeof value.namespace === 'string'
        && (value.type === 'direct' || value.type === 'group' || value.type === 'topic' || value.type === 'support' || value.type === 'calendar_meeting')
        && typeof value.is_private === 'boolean'
        && typeof value.created_at === 'string'
        && typeof value.created_by_user_id === 'string';
}

function _mergeChannelReadIntoItems(state: SyncChannelsSlice, result: Record<string, unknown> | null | undefined) {
    if (!result || typeof result.channel_id !== 'string' || result.channel_id === '') {
        return state;
    }
    const idx = state.items.findIndex((x) => x.channel_id === result.channel_id);
    if (idx === -1) return state;
    const candidate = { ...state.items[idx], ...result };
    if (!isChannelRead(candidate)) return state;
    const merged = _normalizeChannel(candidate);
    const items = state.items.map((x, i) => (i === idx ? merged : x));
    return { ...state, items: Object.freeze(items), byId: { ...state.byId, [merged.channel_id]: merged } };
}

function _normalizeChannel(channel: ChannelRead): ChannelRead {
    const unread = typeof channel.unread_count === 'number' ? channel.unread_count : 0;
    const mention = typeof channel.mention_unread_count === 'number' ? channel.mention_unread_count : 0;
    const preview = typeof channel.last_message_preview === 'string' ? channel.last_message_preview : '';
    const pinnedIds = Array.isArray(channel.pinned_message_ids) ? channel.pinned_message_ids : [];
    return Object.freeze({
        ...channel,
        unread_count: unread,
        mention_unread_count: mention,
        last_message_preview: preview,
        pinned_message_ids: pinnedIds.slice(),
    });
}

function revokeChannel(id: string, ctx: EffectCtx, cause: string): void {
    const state = eventRecord(ctx.getState());
    if (!state) return;
    ctx.dispatch(FILES_EVENTS.ACCESS_REVOKED, {accessScope: syncFileScope(id)}, {source: 'local', causation_id: cause});
    ctx.dispatch('sync/context/channel_revoked', {
        channel_id: id, active: channelsResource.selectors.slice(state).selectedChannelId === id,
    }, {source: 'local', causation_id: cause});
}

export const channelsResource = createResourceCollection({
    name: 'sync/channels',
    baseUrl: '/sync/api/v1/channels',
    idField: 'channel_id',
    latestListOnly: true,
    operations: ['list', 'create'],
    listFetchAllPages: true,
    onListRemoval(row, ctx, cause) {
        if (row.type === 'support') revokeChannel(row.channel_id, ctx, cause);
    },
    transport: 'ws',
    wsTimeoutMs: 5_000,
    toastKeys: {
        create: 'sync:channels.toast_created',
        create_error: 'sync:channels.err_create',
    },
    mapItem: _normalizeChannel,
    extraInitial: {
        selectedChannelId: null,
        peerReadByChannel: Object.freeze({}),
        membersByChannel: Object.freeze({}),
    },
    extraEvents: {
        SELECTED: 'channel_selected',
        READ_RECEIVED: 'read_received',
        LANE_CHANGED: 'lane_changed',
    },
    actions: {
        selectChannel: 'channel_selected',
    },
    extraEffect(event, ctx, events): boolean {
        if (event.type === syncDirectOp.events.SUCCEEDED) return reloadLastList(ctx, channelsResource);
        if (isPlatformEventType(event, 'worktracker/work_queue/access_changed')) {
            const {removed, user_id} = event.payload;
            const root = eventRecord(ctx.getState());
            if (!root || !isSupportAccessChange(event.payload, eventRecord(eventRecord(root.auth)?.user)?.user_id)) return false;
            if (removed) {
                const channels = channelsResource.selectors.slice(root);
                for (const row of channels.items) {
                    if (row.type === 'support' && row.support_requester_id && row.support_requester_id !== user_id) {
                        revokeChannel(row.channel_id, ctx, event.id);
                    }
                }
            }
            return reloadLastList(ctx, channelsResource);
        }
        if (isPlatformEventType(event, 'sync/channel/member_added')) {
            const root = eventRecord(ctx.getState());
            if (!root || eventRecord(eventRecord(root.auth)?.user)?.user_id !== event.payload.added_user_id) return false;
            const channels = channelsResource.selectors.slice(root);
            if (channels.items.some(row => row.channel_id === event.payload.channel_id)) return false;
            return reloadLastList(ctx, channelsResource);
        }
        const created = isPlatformEventType(event, 'sync/message/created');
        const updated = isPlatformEventType(event, 'sync/message/updated');
        const deleted = isPlatformEventType(event, 'sync/message/deleted');
        const receipt = isPlatformEventType(event, 'sync/channel/read_updated');
        if (!created && !updated && !deleted && !receipt) return false;
        const root = eventRecord(ctx.getState());
        if (!root) return false;
        const viewer = eventRecord(eventRecord(root.auth)?.user)?.user_id;
        const channels = channelsResource.selectors.slice(root);
        const channel = channels.items.find(item => item.channel_id === event.payload.channel_id);
        if (!channel || typeof viewer !== 'string' || !viewer) return false;
        const thread = event.payload.thread_id;
        if (thread) {
            if (!receipt || event.payload.reader_user_id === viewer) {
                ctx.dispatch('sync/messages_store/thread_changed', {
                    channel_id: event.payload.channel_id, thread_id: thread,
                }, {causation_id: event.id, source: 'local'});
            }
            return true;
        }
        if (receipt) {
            const row = event.payload;
            const own = row.reader_user_id === viewer;
            const previous = own ? viewerPosition(channel) : channels.peerReadByChannel[row.channel_id];
            if (!row.reader_user_id || covers(previous, row.read_at, row.message_id)) return true;
            if (events.READ_RECEIVED) ctx.dispatch(events.READ_RECEIVED, {
                ...row, own,
            }, {causation_id: event.id, source: 'local'});
            if (own && channel.unread_count && channel.last_message_at && channel.last_message_id
                && !covers({at: row.read_at, id: row.message_id}, channel.last_message_at, channel.last_message_id)) {
                // A newer arrival raced this receipt. Only the server knows which remaining rows mention us.
                reloadLastList(ctx, channelsResource);
            }
            return true;
        }
        const latest = channel.last_message_id === event.payload.message_id;
        if (deleted) {
            // Previous content may be outside the loaded messages. The server owns the read horizon.
            if (latest || channel.unread_count) reloadLastList(ctx, channelsResource);
            return true;
        }
        const row = event.payload;
        if ((updated && !latest) || (created && latest)) return true;
        if (!latest && channel.last_message_at && channel.last_message_id
            && covers({at: channel.last_message_at, id: channel.last_message_id}, row.sent_at, row.message_id)) return true;
        const incoming = created && row.sender.user_id !== viewer
            && !covers(viewerPosition(channel), row.sent_at, row.message_id);
        const mentioned = incoming && row.mentioned_user_ids?.includes(viewer);
        if (events.LANE_CHANGED) ctx.dispatch(events.LANE_CHANGED, {
            channel_id: row.channel_id,
            last_message_id: row.message_id,
            last_message_at: row.sent_at,
            last_message_preview: channel.support_requester_id ? null : row.preview,
            unread_count: (channel.unread_count ?? 0) + (incoming ? 1 : 0),
            mention_unread_count: (channel.mention_unread_count ?? 0) + (mentioned ? 1 : 0),
        }, {causation_id: event.id, source: 'local'});
        return true;
    },
    extraReducer: (state: SyncChannelsSlice, event, events) => {
        const s = state;
        switch (event.type) {
            case 'sync/context/channel_revoked': {
                const p = eventRecord(event.payload);
                if (!p || typeof p.channel_id !== 'string') return s;
                const id = p.channel_id;
                const byId = {...s.byId};
                const membersByChannel = {...s.membersByChannel};
                const peerReadByChannel = {...s.peerReadByChannel};
                delete byId[id];
                delete membersByChannel[id];
                delete peerReadByChannel[id];
                return {...s, byId, membersByChannel, peerReadByChannel, items: s.items.filter(c => c.channel_id !== id),
                    selectedChannelId: s.selectedChannelId === id ? null : s.selectedChannelId};
            }
            case 'sync/context/company_cleared': {
                return {
                    ...s,
                    items: Object.freeze([]),
                    byId: Object.freeze({}),
                    loading: false,
                    error: null,
                    busyIds: Object.freeze({}),
                    lastError: Object.freeze({}),
                    selectedChannelId: null,
                    peerReadByChannel: Object.freeze({}),
                    membersByChannel: Object.freeze({}),
                };
            }
            case 'sync/channels/channel_selected': {
                const p = eventRecord(event.payload);
                const channelId = p !== null && typeof p.channelId === 'string' ? p.channelId : null;
                return { ...s, selectedChannelId: channelId };
            }
            case 'sync/channel/created': {
                if (!isPlatformEventType(event, 'sync/channel/created')) return state;
                const raw = event.payload;
                if (s.items.some((x) => x.channel_id === raw.channel_id)) return state;
                const item = _normalizeChannel(raw);
                return { ...s, items: Object.freeze([...s.items, item]) };
            }
            case 'sync/channel/notifications_updated':
                if (!isPlatformEventType(event, 'sync/channel/notifications_updated')) return state;
                return _mergeChannelReadIntoItems(s, event.payload);
            case 'sync/channel/updated': {
                if (!isPlatformEventType(event, 'sync/channel/updated')) return state;
                return _mergeChannelReadIntoItems(s, event.payload);
            }
            case 'sync/channels/read_received': {
                const p = eventRecord(event.payload);
                if (!p || typeof p.channel_id !== 'string' || typeof p.message_id !== 'string'
                    || typeof p.read_at !== 'string' || typeof p.own !== 'boolean') return state;
                const position = {at: p.read_at, id: p.message_id};
                if (p.own === false && covers(s.peerReadByChannel[p.channel_id], p.read_at, p.message_id)) return state;
                if (!p.own) return {...s, peerReadByChannel: Object.freeze({...s.peerReadByChannel, [p.channel_id]: position})};
                const channel = s.items.find(item => item.channel_id === p.channel_id);
                if (!channel || covers(viewerPosition(channel), p.read_at, p.message_id)) return state;
                const caughtUp = !channel.last_message_at || !channel.last_message_id
                    || covers(position, channel.last_message_at, channel.last_message_id);
                return _mergeChannelReadIntoItems(s, {
                    channel_id: p.channel_id, last_read_at: p.read_at, last_read_message_id: p.message_id,
                    ...(caughtUp ? {unread_count: 0, mention_unread_count: 0} : {}),
                });
            }
            case 'sync/channel/member_added': {
                if (!isPlatformEventType(event, 'sync/channel/member_added')) return state;
                const p = event.payload;
                const cur = s.membersByChannel[p.channel_id];
                if (!Array.isArray(cur)) return state;
                if (cur.some((m) => m.user_id === p.added_user_id)) return state;
                return {
                    ...s,
                    membersByChannel: Object.freeze({
                        ...s.membersByChannel,
                        [p.channel_id]: Object.freeze([...cur, { user_id: p.added_user_id }]),
                    }),
                };
            }
            case 'sync/messages_pin/succeeded':
            case 'sync/channel/pins_changed': {
                const p = isPlatformEventType(event, 'sync/channel/pins_changed')
                    ? event.payload : eventRecord(eventRecord(event.payload)?.result);
                if (!p || typeof p.channel_id !== 'string' || !Array.isArray(p.pinned_message_ids)) return state;
                const pinned = p.pinned_message_ids.filter((id): id is string => typeof id === 'string');
                const idx = s.items.findIndex((x) => x.channel_id === p.channel_id);
                if (idx === -1) return state;
                const items = s.items.map((x, i) => (i === idx ? _normalizeChannel({ ...x, pinned_message_ids: pinned }) : x));
                return { ...s, items: Object.freeze(items) };
            }
            case 'sync/channel_update/succeeded':
            case 'sync/channel_notifications_update/succeeded': {
                const payload = eventRecord(event.payload);
                const result = payload !== null && isPlainRecord(payload.result) ? payload.result : null;
                return _mergeChannelReadIntoItems(s, result);
            }
            case 'sync/channels/lane_changed':
                return _mergeChannelReadIntoItems(s, eventRecord(event.payload));
            case 'sync/channel_mark_read/succeeded': {
                const payload = eventRecord(event.payload);
                const request = eventRecord(payload?.request);
                if (request?.thread_id) return state;
                const channel = s.items.find(item => item.channel_id === request?.channel_id);
                if (!channel || !channel.last_message_id || !channel.last_message_at
                    || channel.last_message_id !== request?.through_message_id) return state;
                return _mergeChannelReadIntoItems(s, {
                    channel_id: channel.channel_id, last_read_at: channel.last_message_at,
                    last_read_message_id: channel.last_message_id, unread_count: 0, mention_unread_count: 0,
                });
            }
            default:
                return state;
        }
    },
});

export const channelMarkReadOp = createAsyncOp({
    name: 'sync/channel_mark_read',
    transport: 'ws',
    wsTimeoutMs: 3_000,
    silent: true,
    commandType: 'sync/channels/mark_read_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/read' },
});

export const channelTypingOp = createAsyncOp({
    name: 'sync/channel_typing',
    transport: 'ws',
    wsTimeoutMs: 2_000,
    silent: true,
    commandType: 'sync/channels/typing_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/typing' },
});

export const channelUpdateOp = createAsyncOp({
    name: 'sync/channel_update',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    successToastKey: 'sync:channels.toast_updated',
    errorToastKey: 'sync:channels.err_update',
    commandType: 'sync/channels/update_requested',
    restMirror: { method: 'PATCH', path: '/sync/api/v1/channels/:channel_id' },
});

export const channelAddMemberOp = createAsyncOp({
    name: 'sync/channel_add_member',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    successToastKey: 'sync:channels.toast_member_added',
    errorToastKey: 'sync:channels.err_member_add',
    commandType: 'sync/channels/add_member_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/members' },
});

export const channelMembersListOp = createAsyncOp({
    name: 'sync/channel_members_list',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    commandType: 'sync/channels/list_members_requested',
    restMirror: { method: 'GET', path: '/sync/api/v1/channels/:channel_id/members' },
});

export const channelNotificationsUpdateOp = createAsyncOp({
    name: 'sync/channel_notifications_update',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    successToastKey: 'sync:channels.toast_notifications_updated',
    errorToastKey: 'sync:channels.err_notifications',
    commandType: 'sync/channels/notification_settings_update_requested',
    restMirror: { method: 'PATCH', path: '/sync/api/v1/channels/:channel_id/notification-settings' },
});


export const channelInvitePreviewOp = createAsyncOp({
    name: 'sync/channel_invite_preview',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    commandType: 'sync/channel_invites/preview_requested',
    restMirror: { method: 'GET', path: '/sync/api/v1/channel-invites/:link_token/preview' },
});

export const channelInviteJoinOp = createAsyncOp({
    name: 'sync/channel_invite_join',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    commandType: 'sync/channel_invites/join_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channel-invites/:link_token/join' },
});


export const channelInvitesGetOp = createAsyncOp({
    name: 'sync/channel_invites_get',
    readOnly: false, // GET can issue a channel invite link.
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    commandType: 'sync/channel_invites/get_requested',
    restMirror: { method: 'GET', path: '/sync/api/v1/channels/:channel_id/invite' },
});

export const channelInvitesUpdateOp = createAsyncOp({
    name: 'sync/channel_invites_update',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    commandType: 'sync/channel_invites/update_requested',
    restMirror: { method: 'PUT', path: '/sync/api/v1/channels/:channel_id/invite' },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'sync/channels': typeof channelsResource;
        'sync/channel_mark_read': typeof channelMarkReadOp;
        'sync/channel_typing': typeof channelTypingOp;
        'sync/channel_update': typeof channelUpdateOp;
        'sync/channel_add_member': typeof channelAddMemberOp;
        'sync/channel_members_list': typeof channelMembersListOp;
        'sync/channel_notifications_update': typeof channelNotificationsUpdateOp;
        'sync/channel_invite_preview': typeof channelInvitePreviewOp;
        'sync/channel_invite_join': typeof channelInviteJoinOp;
        'sync/channel_invites_get': typeof channelInvitesGetOp;
        'sync/channel_invites_update': typeof channelInvitesUpdateOp;
    }
}
