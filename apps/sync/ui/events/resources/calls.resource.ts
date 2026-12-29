/**
 * Звонки Sync — звонки, ссылки, токены, запись.
 *
 * Все операции через WS (single canonical path), кроме UI-state в
 * `createSlice('sync/call_ui')`. Каждая фабрика задаёт явный `commandType`
 * — каноничный backend-handler в `apps/sync/realtime/command_router.py`.
 *
 * REST-зеркала живут в `apps/sync/api/calls.py` и вызывают те же `op_*`.
 */

import {
    createAsyncOp,
    createSlice,
    CoreEvents,
    HttpError,
    WsTransportError,
} from '@platform/lib/events/index.js';
import type { EffectCtx, PlatformEvent } from '@platform/lib/events/contract.js';
import { SYNC_OVERLAY_OPENED } from '../types.js';
import type { SyncCallUiSlice } from '../sync.types.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';

function callRecord(payload: unknown): Record<string, unknown> | null {
    return isPlainRecord(payload) ? payload : null;
}

/**
 * У `silent: true` фабрика не шлёт errorToastKey; показываем текст ошибки
 * сервера/транспорта (error_detail WS, тело HTTP) в одном тосте.
 */
function _syncOpToastOnFailure(ctx: EffectCtx, err: unknown, event: PlatformEvent) {
    if (!(err instanceof HttpError) && !(err instanceof WsTransportError)) return;
    const msg = typeof err.message === 'string' ? err.message : '';
    if (msg === '') return;
    ctx.dispatch(
        CoreEvents.UI_TOAST_SHOW,
        { type: 'error', message: msg },
        { causation_id: event.id, source: 'local' },
    );
}

// ============================================================================
// Операции чтения звонков
// ============================================================================

export const callDeviceOp = createAsyncOp({
    name: 'sync/call_device',
    transport: 'http',
    silent: true,
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/join/:call_id/device' },
    request: async ({ payload }) => {
        const { httpRequest } = await import('@platform/lib/events/http.js');
        const pl = callRecord(payload);
        if (!pl || typeof pl.call_id !== 'string' || !isPlainRecord(pl.body)) throw new Error('device action required');
        await httpRequest({ method: 'POST', url: `/sync/api/v1/calls/join/${encodeURIComponent(pl.call_id)}/device`, body: pl.body });
        return true;
    },
});

export const callTokenOp = createAsyncOp({
    name: 'sync/call_token',
    transport: 'http',
    silent: true,
    onFailure: _syncOpToastOnFailure,
    restMirror: { method: 'GET', path: '/sync/api/v1/calls/:call_id/token' },
    request: async ({ payload }) => {
        const { httpRequest } = await import('@platform/lib/events/http.js');
        const pl = callRecord(payload);
        if (!pl || typeof pl.call_id !== 'string' || !pl.call_id) throw new Error('call_id required');
        return httpRequest({ method: 'GET', url: `/sync/api/v1/calls/${encodeURIComponent(pl.call_id)}/token` });
    },
});

// Инициатор и присоединившийся участник получают один CallRead. Обрабатываем
// ответ здесь, даже если входящий звонок или строка чата уже исчезли из DOM.
function openCallOverlay(ctx: EffectCtx, result: unknown, event: PlatformEvent) {
    const call = callRecord(result);
    if (!call) return;
    const { call_id: callId, channel_id: channelId } = call;
    if (typeof callId !== 'string' || !callId || typeof channelId !== 'string' || !channelId) return;
    const state = callRecord(ctx.getState());
    const stack = callRecord(state?.modals)?.stack;
    const meta = { causation_id: event.id, source: 'local' as const };
    if (Array.isArray(stack) && stack.some((item: unknown) =>
        isPlainRecord(item) && item.kind === 'sync.call_overlay' && item.closing !== true
        && callRecord(item.props)?.callId === callId,
    )) {
        ctx.dispatch('sync/call_ui/overlay_expanded', null, meta);
        return;
    }
    ctx.dispatch(SYNC_OVERLAY_OPENED, call, meta);
    ctx.dispatch(CoreEvents.UI_MODAL_OPEN, {
        kind: 'sync.call_overlay',
        props: { callId, channelId },
        replaceKinds: ['sync.call_overlay'],
    }, meta);
}

export const callInviteOp = createAsyncOp({
    name: 'sync/calls_invite',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    onSuccess: openCallOverlay,
    commandType: 'sync/calls/invite_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/invite' },
});

export const callAcceptOp = createAsyncOp({
    name: 'sync/calls_accept',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    onSuccess: openCallOverlay,
    commandType: 'sync/calls/accept_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/:call_id/accept' },
});

export const callDeclineOp = createAsyncOp({
    name: 'sync/calls_decline',
    transport: 'ws',
    wsTimeoutMs: 3_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    commandType: 'sync/calls/decline_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/:call_id/decline' },
});

export const callHangupOp = createAsyncOp({
    name: 'sync/calls_hangup',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    commandType: 'sync/calls/hangup_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/:call_id/hangup' },
});

export const callRecordingStartOp = createAsyncOp({
    name: 'sync/calls_recording_start',
    transport: 'ws',
    wsTimeoutMs: 25_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    commandType: 'sync/calls/recording_start_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/:call_id/recording/start' },
});

export const callRecordingStopOp = createAsyncOp({
    name: 'sync/calls_recording_stop',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    commandType: 'sync/calls/recording_stop_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/:call_id/recording/stop' },
});

export const callEmployeeInviteOp = createAsyncOp({
    name: 'sync/calls_employee_invite',
    transport: 'ws',
    wsTimeoutMs: 15_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    commandType: 'sync/calls/employee_invite_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/:call_id/employees' },
});

export const callAdminTransferOp = createAsyncOp({
    name: 'sync/calls_admin_transfer',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    commandType: 'sync/calls/admin_transfer_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/:call_id/admin/transfer' },
});

export const callMediaOp = createAsyncOp({
    name: 'sync/calls_media',
    transport: 'ws',
    wsTimeoutMs: 2_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    commandType: 'sync/calls/media_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/:call_id/media' },
});

// ============================================================================
// Ad-hoc-встреча: канал создаётся через `sync/channels/create_requested` (WS).
// Сразу после создания UI вызывает `sync/calls_invite` и открывает оверлей
// (`sync-sidebar._startAdhocCallSession`), как кнопка звонка в шапке чата.
// ============================================================================

export const channelCreateAdhocCallOp = createAsyncOp({
    name: 'sync/channel_create_adhoc_call',
    transport: 'ws',
    wsTimeoutMs: 8_000,
    silent: true,
    onFailure: _syncOpToastOnFailure,
    commandType: 'sync/channels/create_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/channels/' },
});

// ============================================================================
// Календарные ссылки на звонки
// ============================================================================

export const callLinkCreateOp = createAsyncOp({
    name: 'sync/call_link_create',
    transport: 'ws',
    wsTimeoutMs: 5_000,
    // The overlay reports creation failures. Clipboard completion owns the success toast.
    silent: true,
    commandType: 'sync/calls/links_create_requested',
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/links' },
});

// ============================================================================
// UI-состояние звонков
//
// Чистая `createSlice` фабрика без HTTP/WS — slice реагирует на push-события
// `sync/call/*` (server -> client через `platform:events`) и локальные
// UI-действия overlay/incoming.
//
// Компоненты используют `this.useSlice('sync/call_ui')` -> читают `.value`
// и вызывают actions: openOverlay, minimizeOverlay, expandOverlay,
// closeOverlay, requestHangup, setRecordingStatus.
// ============================================================================

function trackedCalls(s: SyncCallUiSlice, tracker: SyncCallUiSlice['activeCallChannels'], channel: unknown) {
    return {
        activeCallChannels: Object.freeze(tracker),
        callsChangedDuringLoad: s.callsChangedDuringLoad && typeof channel === 'string'
            ? Object.freeze([...s.callsChangedDuringLoad, channel]) : s.callsChangedDuringLoad,
    };
}

export const callUiResource = createSlice({
    name: 'sync/call_ui',
    extraInitial: {
        activeCall: null,
        overlayMinimized: false,
        mediaRoute: 'connecting',
        overlayChatOpen: false,
        recordingStatus: 'idle',
        recordingId: null,
        recordingError: null,
        activeCallChannels: Object.freeze({}),
        callsChangedDuringLoad: null,
    },
    extraEvents: {
        OVERLAY_OPENED: 'overlay_opened',
        OVERLAY_MINIMIZED: 'overlay_minimized',
        OVERLAY_EXPANDED: 'overlay_expanded',
        OVERLAY_CLOSED: 'overlay_closed',
        MEDIA_ROUTE_SET: 'media_route_set',
        OVERLAY_CHAT_SET: 'overlay_chat_set',
        HANGUP_REQUESTED: 'hangup_requested',
        ROOM_STATUS_SET: 'room_status_set',
        RECORDING_STATUS_SET: 'recording_status_set',
    },
    actions: {
        openOverlay: 'overlay_opened',
        minimizeOverlay: 'overlay_minimized',
        expandOverlay: 'overlay_expanded',
        closeOverlay: 'overlay_closed',
        setMediaRoute: 'media_route_set',
        setOverlayChatOpen: 'overlay_chat_set',
        requestHangup: 'hangup_requested',
        setRoomStatus: 'room_status_set',
        setRecordingStatus: 'recording_status_set',
    },
    extraReducer: (state: SyncCallUiSlice, event): SyncCallUiSlice => {
        const s = state;
        switch (event.type) {
            case 'sync/context/company_cleared':
                return {...s, activeCallChannels: Object.freeze({}), callsChangedDuringLoad: null};
            case 'sync/channels/list_requested':
                return {...s, callsChangedDuringLoad: Object.freeze([])};
            case 'sync/channels/list_failed':
                return {...s, callsChangedDuringLoad: null};
            case 'sync/channels/list_loaded': {
                const page = callRecord(event.payload);
                if (!page || !Array.isArray(page.items)) return state;
                const tracker = {...s.activeCallChannels};
                for (const row of page.items) {
                    if (!isPlainRecord(row) || typeof row.channel_id !== 'string'
                        || s.callsChangedDuringLoad?.includes(row.channel_id)) continue;
                    if (typeof row.active_call_id === 'string') {
                        tracker[row.channel_id] = {call_id: row.active_call_id, call_type: 'video'};
                    } else if (row.active_call_id === null) delete tracker[row.channel_id];
                }
                return {...s, activeCallChannels: Object.freeze(tracker), callsChangedDuringLoad: null};
            }
            case 'sync/call/incoming': {
                const p = callRecord(event.payload);
                if (!p || typeof p.call_id !== 'string') return state;
                const channelId = typeof p.channel_id === 'string' ? p.channel_id : null;
                const tracker = { ...s.activeCallChannels };
                if (channelId !== null && channelId !== '') {
                    tracker[channelId] = { call_id: p.call_id, call_type: 'video' };
                }
                return {
                    ...s,
                    ...trackedCalls(s, tracker, p.channel_id),
                };
            }
            case SYNC_OVERLAY_OPENED: {
                const p = callRecord(event.payload);
                if (!p || typeof p.call_id !== 'string') return state;
                const tracker = { ...s.activeCallChannels };
                const ch = typeof p.channel_id === 'string' ? p.channel_id : '';
                if (ch !== '') {
                    tracker[ch] = {
                        call_id: p.call_id,
                        call_type: 'video',
                    };
                }
                const isSameCallId =
                    s.activeCall !== null
                    && typeof s.activeCall.call_id === 'string'
                    && s.activeCall.call_id === p.call_id;
                const overlayMinimized = isSameCallId ? s.overlayMinimized : false;
                const activeCall = isSameCallId ? {...s.activeCall, ...p} : p;
                return {
                    ...s,
                    activeCall,
                    mediaRoute: isSameCallId ? s.mediaRoute : 'connecting',
                    recordingId: isSameCallId ? s.recordingId : null,
                    recordingStatus: isSameCallId ? s.recordingStatus : 'idle',
                    recordingError: isSameCallId ? s.recordingError : null,
                    overlayMinimized,
                    overlayChatOpen: isSameCallId && s.overlayChatOpen,
                    ...trackedCalls(s, tracker, p.channel_id),
                };
            }
            case 'sync/call_ui/media_route_set': {
                const p = callRecord(event.payload);
                if (!p || !s.activeCall || s.activeCall.call_id !== p.call_id || s.mediaRoute === p.route) return state;
                const route = p.route;
                if (route !== 'waiting' && route !== 'connecting' && route !== 'switching'
                    && route !== 'direct' && route !== 'sfu' && route !== 'reconnecting') return state;
                return {...s, mediaRoute: route};
            }
            case 'sync/call_ui/overlay_minimized':
                return { ...s, overlayMinimized: true };
            case 'sync/call_ui/overlay_expanded':
                return { ...s, overlayMinimized: false };
            case 'sync/call_ui/overlay_closed':
                return {
                    ...s,
                    activeCall: null,
                    mediaRoute: 'connecting',
                    overlayMinimized: false,
                    overlayChatOpen: false,
                    recordingStatus: 'idle',
                    recordingId: null,
                    recordingError: null,
                };
            case 'sync/call_ui/overlay_chat_set': {
                const p = callRecord(event.payload);
                if (!p || typeof p.open !== 'boolean') return state;
                return { ...s, overlayChatOpen: p.open };
            }
            case 'sync/call_ui/room_status_set': {
                const p = callRecord(event.payload);
                if (!p || !s.activeCall || s.activeCall.call_id !== p.call_id || typeof p.admin !== 'string'
                    || !(p.recording_id === null || typeof p.recording_id === 'string')) return state;
                const recording = p.recording_id !== null;
                const pending = s.recordingStatus === 'starting' && !recording || s.recordingStatus === 'stopping' && recording;
                return {
                    ...s,
                    activeCall: {...s.activeCall, created_by_user_id: p.admin},
                    recordingId: p.recording_id,
                    recordingStatus: pending ? s.recordingStatus : recording ? 'recording' : 'idle',
                };
            }
            case 'sync/call_ui/recording_status_set': {
                const p = callRecord(event.payload);
                if (!p || typeof p.status !== 'string') return state;
                return {
                    ...s,
                    recordingStatus: p.status,
                    recordingError: typeof p.error === 'string' ? p.error : null,
                };
            }
            case 'sync/call/ended': {
                const p = callRecord(event.payload);
                if (!p || typeof p.call_id !== 'string') return state;
                const tracker = { ...s.activeCallChannels };
                if (typeof p.channel_id === 'string' && tracker[p.channel_id]?.call_id === p.call_id) {
                    delete tracker[p.channel_id];
                }
                return {
                    ...s,
                    activeCall: s.activeCall && s.activeCall.call_id === p.call_id ? null : s.activeCall,
                    overlayMinimized: s.activeCall && s.activeCall.call_id === p.call_id ? false : s.overlayMinimized,
                    mediaRoute: s.activeCall?.call_id === p.call_id ? 'connecting' : s.mediaRoute,
                    recordingStatus: s.activeCall && s.activeCall.call_id === p.call_id ? 'idle' : s.recordingStatus,
                    ...trackedCalls(s, tracker, p.channel_id),
                };
            }
            case 'sync/call/recording_started':
            case 'sync/call/recording_stopped':
            case 'sync/call/recording_failed': {
                const p = callRecord(event.payload);
                if (!p || !s.activeCall || s.activeCall.call_id !== p.call_id) return state;
                if (typeof p.recording_id !== 'string') return state;
                if (event.type !== 'sync/call/recording_started' && s.recordingId && s.recordingId !== p.recording_id) return state;
                if (event.type === 'sync/call/recording_failed') {
                    return { ...s, recordingStatus: 'failed', recordingError: 'recording_failed' };
                }
                return {
                    ...s,
                    recordingId: p.recording_id,
                    recordingStatus: event.type === 'sync/call/recording_started' ? 'recording' : 'idle',
                    recordingError: null,
                };
            }
            case 'sync/call/admin_changed': {
                const p = callRecord(event.payload);
                if (!p || !s.activeCall || s.activeCall.call_id !== p.call_id) return state;
                const adminUserId = (typeof p.created_by_user_id === 'string' && p.created_by_user_id !== '')
                    ? p.created_by_user_id
                    : s.activeCall.created_by_user_id;
                return {
                    ...s,
                    activeCall: { ...s.activeCall, created_by_user_id: adminUserId },
                };
            }
            default:
                return state;
        }
    },
});

// ============================================================================
// Гостевая страница входа в звонок (HTTP: сокет у гостя может быть не готов)
// ============================================================================

export const callJoinInfoOp = createAsyncOp({
    name: 'sync/call_join_info',
    transport: 'http',
    silent: true,
    onFailure: _syncOpToastOnFailure,
    restMirror: { method: 'GET', path: '/sync/api/v1/calls/join/:link_token' },
    request: async ({ payload }) => {
        const { httpRequest } = await import('@platform/lib/events/http.js');
        const pl = callRecord(payload);
        if (pl === null || typeof pl.link_token !== 'string' || pl.link_token === '') {
            throw new Error('callJoinInfoOp: payload.link_token (non-empty string) required');
        }
        const token = encodeURIComponent(pl.link_token);
        return httpRequest({
            method: 'GET',
            url: `/sync/api/v1/calls/join/${token}`,
        });
    },
});

export const callJoinAcceptOp = createAsyncOp({
    name: 'sync/call_join_accept',
    transport: 'http',
    silent: true,
    onFailure: _syncOpToastOnFailure,
    restMirror: { method: 'POST', path: '/sync/api/v1/calls/join/:link_token' },
    request: async ({ payload }) => {
        const { httpRequest } = await import('@platform/lib/events/http.js');
        const pl = callRecord(payload);
        if (pl === null || typeof pl.link_token !== 'string' || pl.link_token === '') {
            throw new Error('callJoinAcceptOp: payload.link_token (non-empty string) required');
        }
        const token = encodeURIComponent(pl.link_token);
        const body = pl.body;
        if (isPlainRecord(body) || Array.isArray(body)) {
            return httpRequest({
                method: 'POST',
                url: `/sync/api/v1/calls/join/${token}`,
                body,
            });
        }
        return httpRequest({
            method: 'POST',
            url: `/sync/api/v1/calls/join/${token}`,
        });
    },
});

declare module '@platform/lib/events/factory-registry.js' {
    interface PlatformFactoryRegistry {
        'sync/call_device': typeof callDeviceOp;
        'sync/call_token': typeof callTokenOp;
        'sync/calls_invite': typeof callInviteOp;
        'sync/calls_accept': typeof callAcceptOp;
        'sync/calls_decline': typeof callDeclineOp;
        'sync/calls_hangup': typeof callHangupOp;
        'sync/calls_recording_start': typeof callRecordingStartOp;
        'sync/calls_recording_stop': typeof callRecordingStopOp;
        'sync/calls_employee_invite': typeof callEmployeeInviteOp;
        'sync/calls_admin_transfer': typeof callAdminTransferOp;
        'sync/calls_media': typeof callMediaOp;
        'sync/channel_create_adhoc_call': typeof channelCreateAdhocCallOp;
        'sync/call_link_create': typeof callLinkCreateOp;
        'sync/call_ui': typeof callUiResource;
        'sync/call_join_info': typeof callJoinInfoOp;
        'sync/call_join_accept': typeof callJoinAcceptOp;
    }
}
