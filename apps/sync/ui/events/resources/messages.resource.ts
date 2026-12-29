/**
 * Одна команда истории для чата и звонка. Страница привязана к id запроса.
 * События, пришедшие за время чтения, применяются поверх снимка.
 */
import { createAsyncOp, createSlice } from '@platform/lib/events/index.js';
import type { SyncChannelMessagesData, SyncMessagesStoreSlice } from '../sync.types.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import type { EffectCtx, PlatformEvent } from '@platform/lib/events/contract.js';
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

function trackChange(page: HistoryPage, event: PlatformEvent): HistoryPage {
    const data = payloadRecord(event);
    const confirmed = event.type === 'sync/messages_store/send_confirmed';
    const row = confirmed ? _normalizeMessage(data?.message) : data;
    if (!row || typeof row.message_id !== 'string') return page;
    const id = row.message_id;
    const prior = page.changes[id];
    if (prior === null) return page;
    const created = event.type === 'sync/message/created' || confirmed;
    let change: HistoryPage['changes'][string];
    if (event.type === 'sync/message/deleted') {
        change = null;
    } else {
        let patch: Record<string, unknown>;
        if (event.type === 'sync/message/reaction_changed') patch = {reactions: row.reactions};
        else if (event.type === 'sync/message/status_changed') patch = {status: row.status};
        else if (event.type === 'sync/message/updated' || created) patch = row;
        else return page;
        // An acknowledgement may follow an edit of the same, already delivered message.
        change = {
            created: created || !!prior?.created,
            patch: created ? {...patch, ...prior?.patch} : {...prior?.patch, ...patch},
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
    const rows = new Map(items.map(item => [item.message_id, item]));
    if (page.older) {
        for (const item of channel.items) rows.set(item.message_id, item);
    }
    for (const [id, change] of Object.entries(page.changes)) {
        if (change === null) rows.delete(id);
        else if (rows.has(id) || change.created) rows.set(id, Object.freeze({...rows.get(id), ...change.patch}));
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

export const messagesForwardOp = createAsyncOp({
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
            case 'sync/messages_store/draft_saved': {
                const p = payloadRecord(event);
                if (!p || typeof p.key !== 'string' || typeof p.text !== 'string' ||
                    typeof p.callId !== 'string' || !Array.isArray(p.attachments) || !p.attachments.every(isPlainRecord)) {
                    throw new Error('sync: invalid draft');
                }
                const drafts = {...s.drafts};
                if (p.text || p.attachments.length) {
                    drafts[p.key] = Object.freeze({text: p.text, callId: p.callId, attachments: Object.freeze([...p.attachments])});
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
                    return {
                        ...cur,
                        items: Object.freeze([...cur.items, m]),
                        pendingByLocalId: Object.freeze(pending),
                    };
                });
            }
            case 'sync/message/updated': {
                const m = isPlatformEventType(event, 'sync/message/updated')
                    ? _normalizeMessage(event.payload)
                    : null;
                if (!m || typeof m.channel_id !== 'string' || typeof m.message_id !== 'string') return state;
                return updateChannel(m.channel_id, (cur) => {
                    const idx = cur.items.findIndex((x) => x.message_id === m.message_id);
                    if (idx === -1) return cur;
                    const items = cur.items.map((x, i) => (i === idx ? Object.freeze({ ...x, ...m }) : x));
                    return { ...cur, items: Object.freeze(items) };
                });
            }
            case 'sync/message/deleted': {
                if (!isPlatformEventType(event, 'sync/message/deleted')) return state;
                const p = event.payload;
                return updateChannel(p.channel_id, (cur) => ({
                    ...cur,
                    items: Object.freeze(cur.items.filter((x) => x.message_id !== p.message_id)),
                }));
            }
            case 'sync/message/reaction_changed': {
                if (!isPlatformEventType(event, 'sync/message/reaction_changed')) return state;
                const p = event.payload;
                const reactions = Array.isArray(p.reactions) ? p.reactions : [];
                return updateChannel(p.channel_id, (cur) => {
                    const idx = cur.items.findIndex((x) => x.message_id === p.message_id);
                    if (idx === -1) return cur;
                    const items = cur.items.map((x, i) => (i === idx ? Object.freeze({ ...x, reactions }) : x));
                    return { ...cur, items: Object.freeze(items) };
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
