/**
 * Одна команда истории для чата и звонка. Страница привязана к id запроса.
 * События, пришедшие за время чтения, применяются поверх снимка.
 */
import type { MessageAddress, MessageRead, OffsetPage_MessageRead_ } from '@platform/lib/events/wire/sync.gen.js';
import { createAsyncOp, createSlice, opSucceededResult } from '@platform/lib/events/index.js';
import type { SyncChannelMessagesData, SyncMessagesStoreSlice } from '../sync.types.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import type { EffectCtx, PlatformEvent } from '@platform/lib/events/contract.js';
import { before } from '@platform/lib/utils/instant.js';
import { syncSupportConfirmOp } from './support.resource.js';
import { isPlatformEventType, isPlainRecord } from '@platform/lib/events/payload.js';
import { historyRequest, messagePagination } from '../../_helpers/message-actions.js';

function createEmptyChannelData(): SyncChannelMessagesData {
    const items: Record<string, unknown>[] = [];
    Object.freeze(items);
    const pendingByLocalId: Record<string, Record<string, unknown>> = {};
    Object.freeze(pendingByLocalId);
    const pagination = {
        oldestCursor: null,
    };
    Object.freeze(pagination);
    const data: SyncChannelMessagesData = {
        items,
        pendingByLocalId,
        earlySupport: Object.freeze([]),
        page: null,
        loadedId: null,
        olderError: null,
        error: null,
        pagination,
    };
    Object.freeze(data);
    return data;
}

const EMPTY_CHANNEL_DATA = createEmptyChannelData();

function _getChannelData(state: SyncMessagesStoreSlice, channelId: unknown): SyncChannelMessagesData {
    if (typeof channelId !== 'string' || channelId === '') return EMPTY_CHANNEL_DATA;
    const data = state.byChannelId[channelId];
    if (data !== undefined) return data;
    return EMPTY_CHANNEL_DATA;
}

function payloadRecord(event: { payload: unknown }): Record<string, unknown> | null {
    return isPlainRecord(event.payload) ? event.payload : null;
}

function failOutgoingMessage(ctx: EffectCtx, err: unknown, event: PlatformEvent): void {
    if (!(err instanceof Error) || err.message.length === 0) {
        throw new Error('sync/messages_send: failure message required');
    }
    const payload = payloadRecord(event);
    const body = payload !== null && isPlainRecord(payload.body) ? payload.body : null;
    const localId = body !== null && typeof body.local_id === 'string' ? body.local_id : '';
    const channelId = payload !== null && typeof payload.channel_id === 'string' ? payload.channel_id : '';
    if (localId === '' || channelId === '') {
        throw new Error('sync/messages_send: channel_id and body.local_id required');
    }
    ctx.dispatch(
        'sync/messages_store/optimistic_failed',
        { channelId, localId, message: err.message },
        { causation_id: event.id, source: 'local' },
    );
}

function _normalizeMessage(message: unknown): Record<string, unknown> | null {
    if (!isPlainRecord(message)) return null;
    const messageId = typeof message.message_id === 'string' && message.message_id !== ''
        ? message.message_id
        : null;
    return Object.freeze({
        ...message,
        message_id: messageId,
        contents: Array.isArray(message.contents) ? message.contents : [],
        reactions: Array.isArray(message.reactions) ? message.reactions : [],
    });
}

function _normalizeMessages(items: unknown): Record<string, unknown>[] {
    if (!Array.isArray(items)) return [];
    const messages: Record<string, unknown>[] = [];
    for (const item of items) {
        const message = _normalizeMessage(item);
        if (message === null) {
            throw new Error('sync/messages: message must be an object');
        }
        messages.push(message);
    }
    return messages;
}

type HistoryPage = NonNullable<SyncChannelMessagesData['page']>;

function mergeMessage(current: Record<string, unknown> | undefined, patch: Record<string, unknown>) {
    const merged = {...current, ...patch};
    // Broadcast edits and acknowledgements have no viewer-specific read position.
    if (current?.thread_activity) merged.thread_activity = current.thread_activity;
    if (current?.reply_thread_id && !patch.reply_thread_id) merged.reply_thread_id = current.reply_thread_id;
    if (typeof current?.support_updated_at === 'string'
        && (typeof patch.support_updated_at !== 'string' || before(patch.support_updated_at, current.support_updated_at))) {
        merged.support_state = current.support_state;
        merged.support_updated_at = current.support_updated_at;
        if (current.support_thread_id) merged.support_thread_id = current.support_thread_id;
    }
    if (patch.thread_anchor || current?.thread_anchor) {
        Object.assign(merged, {
            thread_anchor: true, contents: [], reactions: [], forwarded_from: null,
            mentioned_user_ids: null, parent_message_id: null, edited_at: null,
            support_thread_id: current?.support_thread_id ?? patch.support_thread_id,
        });
    }
    if (merged.support_thread_id) {
        merged.can_register_question = false;
        delete merged.reply_thread_id;
    }
    return Object.freeze(merged);
}

function threadLink(event: PlatformEvent): Record<string, unknown> | null {
    if (event.type !== 'sync/thread/created' && event.type !== 'sync/threads/created') return null;
    const thread = event.type === 'sync/thread/created' ? event.payload : payloadRecord(event)?.item;
    if (!isPlainRecord(thread) || typeof thread.root_message_id !== 'string'
        || typeof thread.thread_id !== 'string' || typeof thread.channel_id !== 'string') return null;
    return {message_id: thread.root_message_id, channel_id: thread.channel_id, reply_thread_id: thread.thread_id};
}

function trackChange(page: HistoryPage, event: PlatformEvent): HistoryPage {
    const data = payloadRecord(event);
    const confirmed = event.type === 'sync/messages_store/send_confirmed';
    const row = confirmed ? _normalizeMessage(data?.message) : threadLink(event) ?? data;
    if (!row || typeof row.message_id !== 'string') return page;
    const id = row.message_id;
    const prior = page.changes[id];
    if (prior === null) return page;
    const created = event.type === 'sync/message/created' || confirmed;
    let change: HistoryPage['changes'][string];
    if (event.type === 'sync/message/deleted') {
        change = row.anchor_thread_id ? {
            created: !!prior?.created,
            patch: mergeMessage(prior?.patch, {thread_anchor: true, support_thread_id: row.anchor_thread_id}),
        } : null;
    } else {
        let patch: Record<string, unknown>;
        if (event.type === 'sync/message/reaction_changed') patch = {reactions: row.reactions};
        else if (event.type === 'sync/message/support_changed') {
            const previous = prior?.patch.support_updated_at;
            if (typeof row.support_updated_at !== 'string'
                || (typeof previous === 'string' && !before(previous, row.support_updated_at))) return page;
            patch = {support_thread_id: row.support_thread_id, support_state: row.support_state, support_updated_at: row.support_updated_at};
        }
        else if (event.type === 'sync/message/status_changed') patch = {status: row.status};
        else if (event.type === 'sync/message/updated' || event.type === 'sync/thread/created'
            || event.type === 'sync/threads/created' || created) patch = row;
        else return page;
        // An acknowledgement may follow an edit of the same, already delivered message.
        change = {
            created: created || !!prior?.created,
            patch: created && prior ? mergeMessage(patch, prior.patch) : mergeMessage(prior?.patch, patch),
        };
    }
    return {...page, changes: Object.freeze({...page.changes, [id]: change})};
}

function ownedReceipt(candidate: Record<string, unknown> | undefined, row: Record<string, unknown>): boolean {
    return isPlainRecord(candidate?.sender) && isPlainRecord(row.sender)
        && typeof candidate.sender.user_id === 'string' && candidate.sender.user_id === row.sender.user_id;
}

function reconcilePending(channel: SyncChannelMessagesData, rows: readonly Record<string, unknown>[]) {
    const current = channel.pendingByLocalId;
    if (!Object.keys(current).length) return current;
    const pending = {...current};
    for (const row of rows) {
        const key = row.local_id;
        if (typeof key === 'string' && ownedReceipt(pending[key], row)) delete pending[key];
    }
    return Object.freeze(pending);
}

function mergePage(channel: SyncChannelMessagesData, page: HistoryPage, items: Record<string, unknown>[]) {
    const versions = new Map<unknown, Record<string, unknown>>();
    for (const item of channel.items) {
        if (item.reply_thread_id) {
            versions.set(item.message_id, {reply_thread_id: item.reply_thread_id});
        } else if (item.support_thread_id) {
            versions.set(item.message_id, {thread_anchor: item.thread_anchor, support_thread_id: item.support_thread_id, support_state: item.support_state, support_updated_at: item.support_updated_at});
        }
    }
    for (const patch of channel.earlySupport) versions.set(patch.message_id, patch);
    const rows = new Map(items.map(item => {
        const version = versions.get(item.message_id);
        return [item.message_id, version ? mergeMessage(version, item) : item] as const;
    }));
    if (page.older) {
        for (const item of channel.items) rows.set(item.message_id, item);
    }
    for (const [id, change] of Object.entries(page.changes)) {
        if (change === null) rows.delete(id);
        else if (rows.has(id) || change.created) rows.set(id, mergeMessage(rows.get(id), change.patch));
    }
    return Object.freeze([...rows.values()]);
}

export const messagesResource = createAsyncOp({
    name: 'sync/messages',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    silent: true,
    commandType: 'sync/messages/list_requested',
    extraEffect(event, ctx, events): boolean {
        if (event.type !== CoreEvents.WS_CONNECTED) return false;
        const root = ctx.getState();
        if (!isPlainRecord(root)) return false;
        const channels = isPlainRecord(root.syncChannels) ? root.syncChannels : null;
        const call = isPlainRecord(root.syncCallUi) ? root.syncCallUi : null;
        const active = isPlainRecord(call?.activeCall) ? call.activeCall : null;
        const store = messagesStoreSlice.selectors.slice(root);
        // The channel and the call can be different. Only reload histories previously opened here.
        for (const id of new Set([channels?.selectedChannelId, active?.channel_id])) {
            if (typeof id !== 'string' || !store.byChannelId[id]) continue;
            const request = historyRequest(store.byChannelId[id], id);
            if (request && events.REQUESTED) ctx.dispatch(events.REQUESTED, request, {causation_id: event.id});
        }
        return true;
    },
    restMirror: { method: 'GET', path: '/sync/api/v1/channels/:channel_id/messages' },
});

export const locateMessageOp = createAsyncOp<MessageAddress>({
    name: 'sync/locate_message',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    silent: true,
    commandType: 'sync/messages/locate_requested',
    restMirror: { method: 'GET', path: '/sync/api/v1/channels/:channel_id/messages/:message_id/address' },
});

export const threadMessagesOp = createAsyncOp<OffsetPage_MessageRead_>({
    name: 'sync/thread_messages',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    silent: true,
    commandType: 'sync/messages/list_thread_requested',
    restMirror: { method: 'GET', path: '/sync/api/v1/channels/:channel_id/threads/:thread_id/messages' },
});

export const messagesSendOp = createAsyncOp({
    name: 'sync/messages_send',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    silent: true,
    commandType: 'sync/messages/send_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/messages' },
    onFailure: failOutgoingMessage,
    onSuccess: (ctx, result, event) => {
        const payload = payloadRecord(event);
        const body = payload !== null && isPlainRecord(payload.body) ? payload.body : null;
        const localId = body && typeof body.local_id === 'string' && body.local_id !== ''
            ? body.local_id
            : null;
        ctx.dispatch(
            'sync/messages_store/send_confirmed',
            { message: result, localId },
            { causation_id: event.id, source: 'local' },
        );
    },
});

export const messagesEditOp = createAsyncOp({
    name: 'sync/messages_edit',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    silent: true,
    commandType: 'sync/messages/edit_requested',
    restMirror: { method: 'PATCH', path: '/sync/api/v1/channels/:channel_id/messages/:message_id' },
});

export const messagesDeleteOp = createAsyncOp({
    name: 'sync/messages_delete',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    silent: true,
    commandType: 'sync/messages/delete_requested',
    restMirror: { method: 'DELETE', path: '/sync/api/v1/channels/:channel_id/messages/:message_id' },
});

export const messagesForwardOp = createAsyncOp<MessageRead>({
    name: 'sync/messages_forward',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    silent: true,
    commandType: 'sync/messages/forward_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/messages/:message_id/forward' },
});

export const messagesReactOp = createAsyncOp({
    name: 'sync/messages_react',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    commandType: 'sync/messages/react_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/messages/:message_id/react' },
});

export const messagesPinOp = createAsyncOp({
    name: 'sync/messages_pin',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    commandType: 'sync/messages/pin_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/pins' },
    onFailure: (ctx, err: unknown, event) => {
        if (!(err instanceof Error) || err.message === '') {
            throw new Error('sync/messages_pin: failure message required');
        }
        ctx.dispatch(
            CoreEvents.UI_TOAST_SHOW,
            { type: 'error', message: err.message },
            { causation_id: event.id },
        );
    },
});

export const messagesTranscribeAudioOp = createAsyncOp({
    name: 'sync/messages_transcribe_audio',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    silent: true,
    commandType: 'sync/messages/transcribe_audio_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/messages/:message_id/transcribe' },
});

export const messagesTranscribeVideoOp = createAsyncOp({
    name: 'sync/messages_transcribe_video',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    silent: true,
    commandType: 'sync/messages/transcribe_video_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/messages/:message_id/transcribe-video' },
});

export const messagesTranscribeCallOp = createAsyncOp({
    name: 'sync/messages_transcribe_call',
    transport: 'ws',
    wsTimeoutMs: 10_000,
    successToastKey: 'sync:bubble.toast_transcribe_call_queued',
    errorToastKey: 'sync:bubble.toast_transcribe_call_failed',
    commandType: 'sync/messages/transcribe_call_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/:channel_id/calls/:call_id/transcribe' },
});

export const messagesStoreSlice = createSlice({
    name: 'sync/messages_store',
    extraInitial: {
        drafts: Object.freeze({}),
        byChannelId: Object.freeze({}),
        replyToMessageId: null,
        editMessageId: null,
        contextMenuTarget: null,
        flashMessageId: null,
        flashSeq: 0,
    },
    extraEvents: {
        REPLY_MODE_SET: 'reply_mode_set',
        EDIT_MODE_SET: 'edit_mode_set',
        CONTEXT_MENU_REQUESTED: 'context_menu_requested',
        CONTEXT_MENU_DISMISSED: 'context_menu_dismissed',
        OPTIMISTIC_ADDED: 'optimistic_added',
        OPTIMISTIC_FAILED: 'optimistic_failed',
        OPTIMISTIC_RESEND_REQUESTED: 'optimistic_resend_requested',
        SEND_CONFIRMED: 'send_confirmed',
        FLASH_REQUESTED: 'flash_requested',
        FLASH_CLEARED: 'flash_cleared',
        DRAFT_SAVED: 'draft_saved',
        THREAD_CHANGED: 'thread_changed',
        THREAD_ACTIVITY: 'thread_activity',
    },
    actions: {
        setReplyMode: 'reply_mode_set',
        setEditMode: 'edit_mode_set',
        showContextMenu: 'context_menu_requested',
        dismissContextMenu: 'context_menu_dismissed',
        addOptimistic: 'optimistic_added',
        failOptimistic: 'optimistic_failed',
        resendOptimistic: 'optimistic_resend_requested',
        flash: 'flash_requested',
        clearFlash: 'flash_cleared',
        saveDraft: 'draft_saved',
    },
    extraReducer: (state: SyncMessagesStoreSlice, event) => {
        const s = state;
        const updateChannel = (channelId: string, updater: (cur: SyncChannelMessagesData) => SyncChannelMessagesData) => {
            const cur = _getChannelData(s, channelId);
            let next = updater(cur);
            if (cur.page && next.page === cur.page) {
                const page = trackChange(cur.page, event);
                if (page !== cur.page) next = {...next, page};
            }
            if (cur === next) return state;
            return {
                ...s,
                byChannelId: Object.freeze({ ...s.byChannelId, [channelId]: Object.freeze(next) }),
            };
        };

        switch (event.type) {
            case 'sync/messages_store/thread_activity': {
                const p = payloadRecord(event);
                if (!p || typeof p.channel_id !== 'string' || !s.byChannelId[p.channel_id]
                    || !Array.isArray(p.message_ids) || !isPlainRecord(p.activity)) return state;
                const ids = new Set(p.message_ids);
                const activity = p.activity;
                return updateChannel(p.channel_id, cur => ({...cur, items: Object.freeze(cur.items.map(row => {
                    if (typeof row.message_id !== 'string' || !ids.has(row.message_id) || !row.support_thread_id) return row;
                    if (!Object.hasOwn(activity, row.message_id)) return Object.freeze({...row, thread_activity: null});
                    const summary = activity[row.message_id];
                    if (!isPlainRecord(summary) || summary.thread_id !== row.support_thread_id) return row;
                    return Object.freeze({...row, thread_activity: summary});
                }))}));
            }
            case 'sync/thread_messages/succeeded': {
                const p = payloadRecord(event);
                const destination = p?.request;
                if (!isPlainRecord(destination)) return state;
                const result = isPlainRecord(p?.result) ? p.result : null;
                const channel = destination?.channel_id;
                const thread = destination?.thread_id;
                if (typeof channel !== 'string' || typeof thread !== 'string' || !s.byChannelId[channel]
                    || !Array.isArray(result?.items)) return state;
                const items = _normalizeMessages(result.items);
                if (items.some(row => row.channel_id !== channel || row.thread_id !== thread)) {
                    throw new Error('sync: unexpected thread message');
                }
                return updateChannel(channel, cur => {
                    const merged = new Map(items.map(item => [item.message_id, item]));
                    for (const row of cur.items) merged.set(row.message_id, row);
                    return {...cur, items: Object.freeze([...merged.values()]), pendingByLocalId: reconcilePending(cur, items)};
                });
            }
            case 'sync/messages_store/draft_saved': {
                const p = payloadRecord(event);
                if (!p || typeof p.key !== 'string' || typeof p.channelId !== 'string' || typeof p.text !== 'string' ||
                    typeof p.callId !== 'string' || !Array.isArray(p.attachments) || !p.attachments.every(isPlainRecord)) {
                    throw new Error('sync: invalid draft');
                }
                const drafts = {...s.drafts};
                if (p.text || p.attachments.length) {
                    drafts[p.key] = Object.freeze({channelId: p.channelId, text: p.text, callId: p.callId, attachments: Object.freeze([...p.attachments])});
                } else {
                    if (!drafts[p.key]) return state;
                    delete drafts[p.key];
                }
                return {...s, drafts: Object.freeze(drafts)};
            }
            case 'sync/call_ui/overlay_closed': {
                const drafts = Object.entries(s.drafts).filter(([, draft]) => !draft.callId);
                if (drafts.length === Object.keys(s.drafts).length) return state;
                return {...s, drafts: Object.freeze(Object.fromEntries(drafts))};
            }
            case 'sync/context/channel_revoked': {
                const p = payloadRecord(event);
                if (!p || typeof p.channel_id !== 'string') return s;
                const byChannelId = {...s.byChannelId};
                delete byChannelId[p.channel_id];
                const drafts = Object.fromEntries(Object.entries(s.drafts).filter(([, row]) => row.channelId !== p.channel_id));
                return {...s, byChannelId, drafts, ...(p.active ? {replyToMessageId: null, editMessageId: null,
                    contextMenuTarget: null, flashMessageId: null} : {})};
            }
            case 'sync/context/company_cleared': {
                return {
                    drafts: Object.freeze({}),
                    byChannelId: Object.freeze({}),
                    replyToMessageId: null,
                    editMessageId: null,
                    contextMenuTarget: null,
                    flashMessageId: null,
                    flashSeq: 0,
                };
            }
            case messagesResource.events.REQUESTED: {
                const p = payloadRecord(event);
                if (!p || typeof p.channel_id !== 'string' || !p.channel_id) return state;
                const older = typeof p.before === 'string' && !!p.before;
                return updateChannel(p.channel_id, cur => ({
                    ...cur,
                    page: {id: event.id, older, changes: Object.freeze({})},
                    error: older ? cur.error : null,
                    olderError: null,
                }));
            }
            case messagesResource.events.FAILED:
            case messagesResource.events.SUCCEEDED: {
                const id = event.meta.causation_id;
                if (!id) return state;
                const channelId = Object.keys(s.byChannelId).find(key => s.byChannelId[key]?.page?.id === id);
                if (!channelId) return state;
                const page = s.byChannelId[channelId]?.page;
                if (!page) return state;
                const p = payloadRecord(event);
                if (event.type === messagesResource.events.FAILED) {
                    const message = p?.message;
                    if (typeof message !== 'string' || !message) throw new Error('sync: missing history error');
                    return updateChannel(channelId, cur => ({
                        ...cur, page: null, ...page.older ? {olderError: message} : {error: message},
                    }));
                }
                const result = p?.result;
                if (!isPlainRecord(result) || !Array.isArray(result.items)) throw new Error('sync: missing message page');
                const items = _normalizeMessages(result.items);
                if (items.some(item => item.channel_id !== channelId || !item.message_id)) {
                    throw new Error('sync: unexpected message in history');
                }
                return updateChannel(channelId, cur => ({
                    ...cur, page: null, loadedId: id,
                    items: mergePage(cur, page, items),
                    earlySupport: cur.earlySupport.filter(patch => !items.some(row => row.message_id === patch.message_id)),
                    pendingByLocalId: reconcilePending(cur, items),
                    pagination: messagePagination(result),
                }));
            }
            case 'sync/message/created':
            case 'sync/messages_store/send_confirmed': {
                const payload = payloadRecord(event);
                const raw = isPlatformEventType(event, 'sync/message/created')
                    ? event.payload
                    : (payload !== null ? payload.message : undefined);
                const m = _normalizeMessage(raw);
                if (!m || typeof m.channel_id !== 'string' || typeof m.message_id !== 'string') return state;
                const localIdFromConfirm = event.type === 'sync/messages_store/send_confirmed'
                    && payload !== null
                    && typeof payload.localId === 'string'
                    && payload.localId !== ''
                    ? payload.localId
                    : null;
                const curChannel = s.byChannelId[m.channel_id];
                const localId = localIdFromConfirm ?? (typeof m.local_id === 'string' ? m.local_id : null);
                const candidate = localId ? curChannel?.pendingByLocalId[localId] : undefined;
                if (event.type === 'sync/messages_store/send_confirmed' && !candidate) return state;
                return updateChannel(m.channel_id, (cur) => {
                    const pending = { ...cur.pendingByLocalId };
                    if (localId && (localIdFromConfirm || ownedReceipt(candidate, m))) delete pending[localId];
                    if (cur.items.some((x) => x.message_id === m.message_id)) {
                        return {
                            ...cur,
                            pendingByLocalId: Object.freeze(pending),
                        };
                    }
                    const version = cur.earlySupport.find(row => row.message_id === m.message_id);
                    return {
                        ...cur,
                        items: Object.freeze([...cur.items, version ? mergeMessage(version, m) : m]),
                        earlySupport: cur.earlySupport.filter(row => row.message_id !== m.message_id),
                        pendingByLocalId: Object.freeze(pending),
                    };
                });
            }
            case 'sync/thread/created':
            case 'sync/threads/created':
            case 'sync/message/updated': {
                const m = isPlatformEventType(event, 'sync/message/updated')
                    ? _normalizeMessage(event.payload)
                    : threadLink(event);
                if (!m || typeof m.channel_id !== 'string' || typeof m.message_id !== 'string') return state;
                return updateChannel(m.channel_id, (cur) => {
                    const idx = cur.items.findIndex((x) => x.message_id === m.message_id);
                    if (idx === -1) return cur;
                    const items = cur.items.map((x, i) => (i === idx ? mergeMessage(x, m) : x));
                    return { ...cur, items: Object.freeze(items) };
                });
            }
            case 'sync/message/deleted': {
                if (!isPlatformEventType(event, 'sync/message/deleted')) return state;
                const p = event.payload;
                return updateChannel(p.channel_id, cur => {
                    const previous = cur.earlySupport.find(row => row.message_id === p.message_id);
                    const earlySupport = cur.earlySupport.filter(row => row.message_id !== p.message_id);
                    if (!p.anchor_thread_id) {
                        const kept = cur.items.filter(row => row.message_id !== p.message_id);
                        return {...cur, items: Object.freeze(kept), earlySupport};
                    }
                    const anchor = {...previous, message_id: p.message_id, channel_id: p.channel_id,
                        support_thread_id: p.anchor_thread_id, thread_anchor: true};
                    if (!cur.items.some(row => row.message_id === p.message_id)) {
                        return {...cur, earlySupport: Object.freeze([...earlySupport, anchor].slice(-50))};
                    }
                    const items = cur.items.map(row => row.message_id === p.message_id ? mergeMessage(row, anchor) : row);
                    return {...cur, items: Object.freeze(items), earlySupport};
                });
            }
            case 'sync/message/reaction_changed': {
                if (!isPlatformEventType(event, 'sync/message/reaction_changed')) return state;
                const p = event.payload;
                const reactions = Array.isArray(p.reactions) ? p.reactions : [];
                return updateChannel(p.channel_id, (cur) => {
                    const idx = cur.items.findIndex((x) => x.message_id === p.message_id);
                    if (idx === -1) return cur;
                    const items = cur.items.map((x, i) => (i === idx && !x.thread_anchor ? Object.freeze({ ...x, reactions }) : x));
                    return { ...cur, items: Object.freeze(items) };
                });
            }
            case syncSupportConfirmOp.events.SUCCEEDED:
            case 'sync/message/support_changed': {
                const p = isPlatformEventType(event, 'sync/message/support_changed')
                    ? event.payload : opSucceededResult(event, syncSupportConfirmOp);
                if (!p) return state;
                return updateChannel(p.channel_id, (cur) => {
                    // The Worktracker event may beat both the send receipt and the Sync root event.
                    if (!cur.items.some(item => item.message_id === p.message_id)) {
                        const previous = cur.earlySupport.find(row => row.message_id === p.message_id);
                        if (previous?.support_updated_at && !before(previous.support_updated_at, p.support_updated_at)) return cur;
                        const earlySupport = cur.earlySupport.filter(row => row.message_id !== p.message_id);
                        return {...cur, earlySupport: Object.freeze([...earlySupport, {...previous, ...p}].slice(-50))};
                    }
                    const items = cur.items.map(item => {
                        if (item.message_id !== p.message_id) return item;
                        if (typeof item.support_updated_at === 'string' && !before(item.support_updated_at, p.support_updated_at)) return item;
                        return mergeMessage(item, p);
                    });
                    return {...cur, items: Object.freeze(items)};
                });
            }
            case 'sync/message/status_changed': {
                if (!isPlatformEventType(event, 'sync/message/status_changed')) return state;
                const p = event.payload;
                const channelId = p.channel_id;
                if (typeof channelId !== 'string' || channelId === '') return state;
                return updateChannel(channelId, (cur) => {
                    const idx = cur.items.findIndex((x) => x.message_id === p.message_id);
                    if (idx === -1) return cur;
                    const items = cur.items.map((x, i) => (i === idx ? Object.freeze({ ...x, status: p.status }) : x));
                    return { ...cur, items: Object.freeze(items) };
                });
            }
            case 'sync/messages_store/reply_mode_set': {
                const messageId = (payloadRecord(event))?.messageId;
                return {
                    ...s,
                    replyToMessageId: typeof messageId === 'string' ? messageId : null,
                    editMessageId: null,
                };
            }
            case 'sync/messages_store/edit_mode_set': {
                const messageId = (payloadRecord(event))?.messageId;
                return {
                    ...s,
                    editMessageId: typeof messageId === 'string' ? messageId : null,
                    replyToMessageId: null,
                };
            }
            case 'sync/messages_store/context_menu_requested': {
                const p = payloadRecord(event);
                if (!p || typeof p.messageId !== 'string') return state;
                if (typeof p.channelId !== 'string' || p.channelId === '') return state;
                return {
                    ...s,
                    contextMenuTarget: Object.freeze({
                        messageId: p.messageId,
                        channelId: p.channelId,
                        x: typeof p.x === 'number' ? p.x : 0,
                        y: typeof p.y === 'number' ? p.y : 0,
                    }),
                };
            }
            case 'sync/messages_store/context_menu_dismissed': {
                return { ...s, contextMenuTarget: null };
            }
            case 'sync/messages_store/optimistic_added': {
                const p = payloadRecord(event);
                if (!p || typeof p.channelId !== 'string' || !p.item) return state;
                const item = _normalizeMessage(p.item);
                const localId = item !== null ? item.local_id : null;
                if (item === null || typeof localId !== 'string' || localId === '') return state;
                return updateChannel(p.channelId, (cur) => ({
                    ...cur,
                    pendingByLocalId: Object.freeze({
                        ...cur.pendingByLocalId,
                        [localId]: Object.freeze({ ...item, _pending: true }),
                    }),
                }));
            }
            case 'sync/messages_store/flash_requested': {
                const p = payloadRecord(event);
                if (!p || typeof p.messageId !== 'string' || p.messageId === '') return state;
                return { ...s, flashMessageId: p.messageId, flashSeq: s.flashSeq + 1 };
            }
            case 'sync/messages_store/flash_cleared':
                return { ...s, flashMessageId: null };
            case 'sync/messages_store/optimistic_failed': {
                const p = payloadRecord(event);
                if (p === null) return state;
                const localId = p.localId;
                if (typeof p.channelId !== 'string' || typeof localId !== 'string') return state;
                if (typeof p.message !== 'string' || p.message === '') {
                    throw new Error('sync/messages_store: failure message required');
                }
                const errorMessage = p.message;
                return updateChannel(p.channelId, (cur) => {
                    if (!cur.pendingByLocalId[localId]) return cur;
                    return {
                        ...cur,
                        pendingByLocalId: Object.freeze({
                            ...cur.pendingByLocalId,
                            [localId]: Object.freeze({
                                ...cur.pendingByLocalId[localId],
                                _pending: false,
                                _error: errorMessage,
                            }),
                        }),
                    };
                });
            }
            case 'sync/messages_store/optimistic_resend_requested': {
                const p = payloadRecord(event);
                if (p === null) return state;
                const localId = p.localId;
                if (typeof p.channelId !== 'string' || typeof localId !== 'string') return state;
                return updateChannel(p.channelId, (cur) => {
                    if (!cur.pendingByLocalId[localId]) return cur;
                    return {
                        ...cur,
                        pendingByLocalId: Object.freeze({
                            ...cur.pendingByLocalId,
                            [localId]: Object.freeze({
                                ...cur.pendingByLocalId[localId],
                                _pending: true,
                                _error: null,
                                status: 'sending',
                            }),
                        }),
                    };
                });
            }
            default:
                return state;
        }
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'sync/messages': typeof messagesResource;
        'sync/locate_message': typeof locateMessageOp;
        'sync/thread_messages': typeof threadMessagesOp;
        'sync/messages_send': typeof messagesSendOp;
        'sync/messages_edit': typeof messagesEditOp;
        'sync/messages_delete': typeof messagesDeleteOp;
        'sync/messages_forward': typeof messagesForwardOp;
        'sync/messages_react': typeof messagesReactOp;
        'sync/messages_pin': typeof messagesPinOp;
        'sync/messages_transcribe_audio': typeof messagesTranscribeAudioOp;
        'sync/messages_transcribe_video': typeof messagesTranscribeVideoOp;
        'sync/messages_transcribe_call': typeof messagesTranscribeCallOp;
        'sync/messages_store': typeof messagesStoreSlice;
    }
}
