/**
 * User WS платформы — один Centrifugo на `/realtime/connection/websocket`.
 *
 * Кадр = `PlatformEvent` (`event_id`, `type`, `company_id`, `meta`, `payload`).
 * Push: `client.on('publication')` по server-side каналам из SESSION JWT.
 * Команда: `centrifuge.rpc('platform.event', PlatformEvent)`. RPC accepted
 * не является исходом бизнеса. Исход — publication `*_succeeded`/`*_failed`
 * с `meta.causation_id = event_id`. Timeout сокета ≠ `*_failed`.
 *
 * В bus диспатчатся только push-факты и терминалы команд; кадры
 * `*_requested` (эхо команды) отбрасываются — команда не является
 * входящим событием клиента.
 *
 * `getToken` читает cookie `auth_token` (SESSION JWT = connection JWT).
 * На HTTP dev-хостах (localhost, *.localhost, lvh.me, *.lvh.me, 127.0.0.1) SDK
 * ходит на `:8000/connection/websocket` напрямую в Centrifugo, не через
 * Granian; на HTTPS `/realtime/connection/websocket` снимает префикс ingress.
 */

import { CoreEvents, assertEventType, createEvent } from '../contract.js';
import { devtoolsLog } from '../devtools.js';
import { isPlainRecord } from '../payload.js';
import { getActivePlatformNamespaceName } from '../../utils/platform-namespace.js';
import { formatPlatformError } from '../../utils/platform-error-message.js';
import { Centrifuge, UnauthorizedError } from 'centrifuge';
import type { PlatformEvent, EffectCtx } from '../contract.js';

// Centrifugo limits the entire UTF-8 frame. Leave room for the RPC envelope and command id.
const MAX_EVENT_BYTES = 4 * 1024 * 1024 - 1024;
const BASE_DELAY_MS = 600;
// В бюджет до отправки входят две попытки подключения и пауза между ними.
const CONNECT_TIMEOUT_MS = 5_000;
const MAX_DELAY_MS = 5_000;
const PRE_CONNECT_MAX_WAIT_MS = 2 * CONNECT_TIMEOUT_MS + MAX_DELAY_MS;

type CentrifugeCtor = typeof Centrifuge;

interface CentrifugeLike {
    state: string;
    on(event: string, cb: (ctx?: unknown) => void): void;
    connect(): void;
    disconnect(): void;
    rpc(method: string, data: unknown): Promise<unknown>;
}

interface QueuedCommand {
    type: string;
    payload: unknown;
    timeoutMs: number;
    expectedSucceeded: string;
    expectedFailed: string;
    causationEventId: string | null;
    eventId?: string;
    resolve: (value: unknown) => void;
    reject: (err: Error) => void;
    expiresAt: number;
    preTimeoutHandle: ReturnType<typeof setTimeout> | null;
}

interface PendingEntry {
    resolve: (value: unknown) => void;
    reject: (err: Error) => void;
    timeoutHandle: ReturnType<typeof setTimeout>;
    expectedSucceeded: string;
    expectedFailed: string;
    type: string;
    terminalLookupActive: boolean;
}

let _CentrifugeCtor: CentrifugeCtor = Centrifuge;
let _UnauthorizedError: typeof UnauthorizedError = UnauthorizedError;

let _client: CentrifugeLike | null = null;
let _connected = false;
let _intentionalClose = false;
let _ctxRef: EffectCtx | null = null;
let _requestSeq = 0;
const _pending = new Map<string, PendingEntry>();
const _preConnectQueue: QueuedCommand[] = [];
// Серверный deadline команды: realtime.command_deadline_seconds (30s) +
// sweeper_interval (5s) + запас сети — к этому моменту терминал
// гарантирован исполнением либо синтетическим deadline_exceeded.
const TERMINAL_LOOKUP_INTERVAL_MS = 1_500;
const TERMINAL_LOOKUP_MAX_ATTEMPTS = 30; // ~45s ожидания исхода

export class WsTransportError extends Error {
    code: string | undefined;

    constructor(message: string, code?: string, readonly trace_id: string | null = null,
        readonly error_params: Readonly<Record<string, string | number | boolean>> | null = null) {
        super(message);
        this.name = 'WsTransportError';
        this.code = code;
    }
}

/** Local connection loss or expired delivery budget. Never constructed from a server frame. */
export class WsConnectionError extends WsTransportError {}

function _hostname(): string {
    if (typeof location.hostname === 'string' && location.hostname.length > 0) {
        return location.hostname;
    }
    const host = location.host;
    if (typeof host !== 'string' || host.length === 0) {
        throw new Error('location.host is required for Centrifugo URL');
    }
    const hostname = host.split(':')[0];
    if (hostname === undefined || hostname.length === 0) {
        throw new Error('location.host is required for Centrifugo URL');
    }
    return hostname;
}

function _isLocalDevHostname(hostname: string): boolean {
    return (
        hostname === 'localhost'
        || hostname === '127.0.0.1'
        || hostname === 'lvh.me'
        || hostname.endsWith('.localhost')
        || hostname.endsWith('.lvh.me')
    );
}

function _centrifugeUrl(): string {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const hostname = _hostname();
    if (proto === 'ws:' && _isLocalDevHostname(hostname)) {
        return `${proto}//${hostname}:8000/connection/websocket`;
    }
    return `${proto}//${location.host}/realtime/connection/websocket`;
}

function _cookieValue(name: string): string {
    if (typeof document === 'undefined' || typeof document.cookie !== 'string') {
        throw new Error(`cookie ${name} is required`);
    }
    const prefix = `${name}=`;
    const parts = document.cookie.split(';');
    for (const part of parts) {
        const trimmed = part.trim();
        if (trimmed.startsWith(prefix)) {
            return decodeURIComponent(trimmed.slice(prefix.length));
        }
    }
    throw new Error(`cookie ${name} is required`);
}

function _decodeJwtPayload(token: string): Record<string, unknown> {
    const parts = token.split('.');
    if (parts.length !== 3) {
        throw new Error('auth_token is not a JWT');
    }
    const segment = parts[1];
    if (segment === undefined) {
        throw new Error('auth_token is not a JWT');
    }
    const normalized = segment.replace(/-/g, '+').replace(/_/g, '/');
    const pad = normalized.length % 4;
    const padded = pad === 0 ? normalized : normalized + '='.repeat(4 - pad);
    const json = atob(padded);
    const payload: unknown = JSON.parse(json);
    if (!isPlainRecord(payload)) {
        throw new Error('JWT payload is required');
    }
    return payload;
}

function _sessionCompanyId(token: string): string {
    const payload = _decodeJwtPayload(token);
    const companyId = payload.company_id;
    if (typeof companyId !== 'string' || companyId.length === 0) {
        throw new Error('SESSION JWT company_id is required');
    }
    return companyId;
}

async function _getToken(): Promise<string> {
    if (typeof document === 'undefined' || typeof document.cookie !== 'string') {
        throw new _UnauthorizedError('auth_token cookie is required');
    }
    if (!document.cookie.split(';').some((part) => part.trim().startsWith('auth_token='))) {
        throw new _UnauthorizedError('auth_token cookie is required');
    }
    return _cookieValue('auth_token');
}

function _generateEventId(): string {
    _requestSeq = (_requestSeq + 1) & 0xffffffff;
    const ts = Date.now().toString(36);
    const seq = _requestSeq.toString(36);
    const rnd = Math.floor(Math.random() * 0xffffff).toString(36);
    return `e_${ts}_${seq}_${rnd}`;
}

interface WsFrame {
    event_id?: string;
    type: string;
    payload?: unknown;
    meta?: { correlation_id?: string; causation_id?: string; trace_id?: string } | undefined;
}

function frameMeta(value: unknown): WsFrame['meta'] {
    if (!isPlainRecord(value)) return undefined;
    const meta: NonNullable<WsFrame['meta']> = {};
    if (typeof value.correlation_id === 'string') meta.correlation_id = value.correlation_id;
    if (typeof value.causation_id === 'string') meta.causation_id = value.causation_id;
    if (typeof value.trace_id === 'string') meta.trace_id = value.trace_id;
    return meta;
}

function wsFrame(value: unknown): WsFrame | null {
    if (!isPlainRecord(value) || typeof value.type !== 'string' || value.type.length === 0) return null;
    const frame: WsFrame = { type: value.type, payload: value.payload, meta: frameMeta(value.meta) };
    if (typeof value.event_id === 'string' && value.event_id) frame.event_id = value.event_id;
    return frame;
}

function publicationFrame(ctx: unknown): WsFrame | null {
    if (!isPlainRecord(ctx)) return null;
    return wsFrame(ctx.data);
}

function scalarErrorParams(value: unknown): Record<string, string | number | boolean> | null {
    if (value === undefined || value === null) return null;
    if (!isPlainRecord(value)) {
        throw new Error('ws: error_params must be an object');
    }
    const params: Record<string, string | number | boolean> = {};
    for (const [key, field] of Object.entries(value)) {
        if (typeof field !== 'string' && typeof field !== 'number' && typeof field !== 'boolean') {
            throw new Error(`ws: error_params.${key} must be a scalar`);
        }
        params[key] = field;
    }
    return params;
}

function disconnectReason(ctx: unknown): string {
    if (!isPlainRecord(ctx) || typeof ctx.reason !== 'string' || ctx.reason.length === 0) {
        return 'disconnected';
    }
    return ctx.reason;
}

function _dispatchPlatformEvent(frame: WsFrame | null | undefined): void {
    if (!frame || typeof frame.type !== 'string') {
        return;
    }
    // Команды (*_requested) — исходящий артефакт клиента, а не входящее событие:
    // серверное эхо команды не попадает в bus, иначе effect фабрики перезапускает
    // запрос и получается бесконечная петля.
    if (frame.type.endsWith('_requested')) {
        return;
    }
    assertEventType(frame.type);
    const meta = {
        source: 'ws' as const,
        correlation_id: frame.meta?.correlation_id,
        causation_id: frame.meta?.causation_id,
        trace_id: frame.meta?.trace_id,
    };
    if (frame.event_id && frame.type.startsWith('notify/')) {
        _ctxRef?.dispatch({ ...createEvent(frame.type, frame.payload, meta), id: frame.event_id });
        return;
    }
    _ctxRef?.dispatch(frame.type, frame.payload === undefined ? null : frame.payload, meta);
}

function _matchPending(frame: WsFrame | null | undefined): boolean {
    if (!frame) {
        return false;
    }
    const causationId = frame.meta && typeof frame.meta.causation_id === 'string'
        ? frame.meta.causation_id
        : null;
    if (causationId === null || !_pending.has(causationId)) {
        return false;
    }
    const entry = _pending.get(causationId);
    if (entry === undefined) {
        throw new Error(`ws: pending command ${causationId} missing`);
    }
    if (entry.expectedSucceeded === frame.type) {
        _pending.delete(causationId);
        clearTimeout(entry.timeoutHandle);
        entry.resolve(frame.payload === undefined ? null : frame.payload);
        return true;
    }
    if (entry.expectedFailed === frame.type) {
        _pending.delete(causationId);
        clearTimeout(entry.timeoutHandle);
        const failurePayload = isPlainRecord(frame.payload) ? frame.payload : null;
        const errorCode = failurePayload === null ? undefined : failurePayload.error_code;
        const code = typeof errorCode === 'string' && errorCode.length > 0 ? errorCode : 'unknown';
        const errorParams = failurePayload === null ? null : scalarErrorParams(failurePayload.error_params);
        const message = formatPlatformError(code, errorParams);
        entry.reject(new WsTransportError(message, code, frame.meta?.trace_id, errorParams));
        return true;
    }
    return false;
}

function _onPublication(ctx: unknown): void {
    const frame = publicationFrame(ctx);
    _ctxRef?.dispatch(CoreEvents.WS_FRAME_RECEIVED, { frame }, { source: 'ws' });
    if (_matchPending(frame)) {
        return;
    }
    _dispatchPlatformEvent(frame);
}

function _open(): void {
    if (_client && (_connected || _client.state === 'connecting')) {
        return;
    }
    _intentionalClose = false;
    const url = _centrifugeUrl();
    _ctxRef?.dispatch(CoreEvents.WS_CONNECT_REQUESTED, { url }, { source: 'system' });
    _client = new _CentrifugeCtor(url, {
        getToken: _getToken,
        timeout: CONNECT_TIMEOUT_MS,
        minReconnectDelay: BASE_DELAY_MS,
        maxReconnectDelay: MAX_DELAY_MS,
    });
    _client.on('connected', () => {
        _connected = true;
        _ctxRef?.dispatch(CoreEvents.WS_CONNECTED, { url }, { source: 'ws' });
        _flushPreConnectQueue();
    });
    // При временном обрыве SDK переходит прямо в connecting.
    _client.on('connecting', (ctxRaw) => {
        if (!_connected) return;
        _connectionLost(ctxRaw);
        _ctxRef?.dispatch(CoreEvents.WS_CONNECT_REQUESTED, { url }, { source: 'ws' });
    });
    _client.on('disconnected', (ctxRaw) => {
        _connectionLost(ctxRaw);
        _rejectAllPreConnect(disconnectedError());
    });
    _client.on('error', (ctxRaw) => {
        if (isPlainRecord(ctxRaw)) devtoolsLog('ws', 'connection error', { type: ctxRaw.type });
    });
    _client.on('publication', _onPublication);
    _client.connect();
}

function _connectionLost(ctxRaw: unknown): void {
    _connected = false;
    const reason = disconnectReason(ctxRaw);
    _ctxRef?.dispatch(CoreEvents.WS_DISCONNECTED, { reason }, { source: 'ws' });
    if (_intentionalClose) return;
    // Уже отправленные команды могли исполниться. Повторять RPC нельзя.
    for (const eventId of _pending.keys()) _scheduleTerminalLookup(eventId);
}

function disconnectedError(): WsTransportError {
    const ErrorType = _intentionalClose ? WsTransportError : WsConnectionError;
    return new ErrorType(formatPlatformError('ws_disconnected'), 'ws_disconnected');
}

function connectionTimeout(): WsTransportError {
    return new WsConnectionError(formatPlatformError('ws_connect_timeout'), 'ws_timeout');
}

function _close(): void {
    _intentionalClose = true;
    _connected = false;
    if (_client) {
        _client.disconnect();
        _client = null;
    }
    _rejectAllPending(disconnectedError());
    _rejectAllPreConnect(disconnectedError());
}

function _rejectAllPending(error: WsTransportError): void {
    for (const [, entry] of _pending) {
        clearTimeout(entry.timeoutHandle);
        entry.reject(error);
    }
    _pending.clear();
}

function _flushPreConnectQueue(): void {
    while (_preConnectQueue.length > 0) {
        const queued = _preConnectQueue.shift();
        if (queued === undefined) {
            throw new Error('ws: pre-connect queue item missing');
        }
        if (queued.preTimeoutHandle !== null) clearTimeout(queued.preTimeoutHandle);
        // В фоновой вкладке таймер мог быть приостановлен до reconnect.
        if (Date.now() >= queued.expiresAt) queued.reject(connectionTimeout());
        else _sendRpcNow(queued);
    }
}

function _rejectAllPreConnect(error: WsTransportError): void {
    while (_preConnectQueue.length > 0) {
        const queued = _preConnectQueue.shift();
        if (queued === undefined) {
            throw new Error('ws: pre-connect queue item missing');
        }
        if (queued.preTimeoutHandle !== null) clearTimeout(queued.preTimeoutHandle);
        queued.reject(error);
    }
}

function _buildCommandEvent(queued: QueuedCommand): { event_id: string; type: string; company_id: string; payload: unknown; meta: Record<string, unknown> } {
    const token = _cookieValue('auth_token');
    const companyId = _sessionCompanyId(token);
    const eventId = queued.causationEventId || _generateEventId();
    return {
        event_id: eventId,
        type: queued.type,
        company_id: companyId,
        payload: queued.payload,
        meta: {
            ts: Date.now(),
            source: 'ws',
            causation_id: eventId,
            namespace: getActivePlatformNamespaceName(companyId),
        },
    };
}

function _sendRpcNow(queued: QueuedCommand): void {
    if (!_client || !_connected) {
        queued.reject(disconnectedError());
        return;
    }
    const event = _buildCommandEvent(queued);
    const encoded = JSON.stringify(event);
    if (encoded.length > MAX_EVENT_BYTES || new TextEncoder().encode(encoded).byteLength > MAX_EVENT_BYTES) {
        queued.reject(new WsTransportError(formatPlatformError('ws_message_too_large'), 'ws_message_too_large'));
        return;
    }
    const eventId = event.event_id;
    const timeoutHandle = setTimeout(() => {
        _scheduleTerminalLookup(eventId);
    }, queued.timeoutMs);
    _pending.set(eventId, {
        resolve: queued.resolve,
        reject: queued.reject,
        timeoutHandle,
        expectedSucceeded: queued.expectedSucceeded,
        expectedFailed: queued.expectedFailed,
        type: queued.type,
        terminalLookupActive: false,
    });
    queued.eventId = eventId;
    _client.rpc('platform.event', event).then(() => undefined, () => {
        if (!_pending.has(eventId)) {
            return;
        }
        // RPC-ошибка ≠ не доставлено: ack мог потеряться после ingest —
        // исход определяет terminal lookup, а не состояние сокета.
        _scheduleTerminalLookup(eventId);
    });
}

function _sleep(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

function _scheduleTerminalLookup(eventId: string): void {
    const entry = _pending.get(eventId);
    if (!entry || entry.terminalLookupActive) {
        return;
    }
    entry.terminalLookupActive = true;
    _ctxRef?.dispatch(CoreEvents.WS_TERMINAL_LOOKUP_STARTED, { type: entry.type }, {
        source: 'ws', causation_id: eventId,
    });
    void _terminalLookupLoop(eventId);
}

async function _terminalLookupLoop(eventId: string): Promise<void> {
    // Timeout RPC и обрыв сокета не являются исходом команды: кадр мог
    // дойти до сервера и исполниться. Опрашиваем /terminal до серверного
    // дедлайна — sweeper гарантирует deadline_exceeded даже для зависшей
    // команды. Фейлить раньше нельзя: повтор оператора создаст вторую
    // команду с новым event_id и спровоцирует дубль мутации.
    for (let attempt = 0; attempt < TERMINAL_LOOKUP_MAX_ATTEMPTS; attempt++) {
        const entry = _pending.get(eventId);
        if (!entry) {
            return;
        }
        try {
            const response = await fetch(
                `/realtime/api/v1/events/${encodeURIComponent(eventId)}/terminal`,
                { credentials: 'include' },
            );
            if (response.ok) {
                const frame = wsFrame(await response.json());
                if (frame === null) {
                    throw new Error('ws: terminal event is not a frame');
                }
                if (_matchPending(frame)) {
                    return;
                }
            }
        } catch (err) {
            devtoolsLog('ws', 'terminal lookup failed', { attempt, error: err instanceof Error ? err.name : typeof err });
        }
        await _sleep(TERMINAL_LOOKUP_INTERVAL_MS);
    }
    const current = _pending.get(eventId);
    if (!current) {
        return;
    }
    _pending.delete(eventId);
    clearTimeout(current.timeoutHandle);
    current.reject(new WsConnectionError(
        formatPlatformError('ws_terminal_timeout'),
        'ws_timeout',
    ));
}

export const platformWs = {
    isOpen(): boolean {
        return Boolean(_client && _connected);
    },

    /**
     * Отправить PlatformEvent `_requested` через Centrifugo RPC, дождаться
     * publication `expectedSucceeded` / `expectedFailed` с causation_id.
     *
     * @param {{
     *   type: string,
     *   payload?: unknown,
     *   timeoutMs: number,
     *   causationEventId?: string|null,
     *   expectedSucceeded: string,
     *   expectedFailed: string,
     * }} opts
     * @returns {Promise<unknown>} payload из expectedSucceeded
     */
    request(opts: {
        type: string;
        payload?: unknown;
        timeoutMs: number;
        causationEventId?: string | null;
        expectedSucceeded: string;
        expectedFailed: string;
    }): Promise<unknown> {
        if (!opts || typeof opts !== 'object') {
            throw new Error('platformWs.request: opts object required');
        }
        if (typeof opts.type !== 'string' || opts.type.length === 0) {
            throw new Error('platformWs.request: opts.type required');
        }
        if (typeof opts.timeoutMs !== 'number' || opts.timeoutMs <= 0) {
            throw new Error('platformWs.request: opts.timeoutMs (positive number) required');
        }
        if (typeof opts.expectedSucceeded !== 'string' || opts.expectedSucceeded.length === 0) {
            throw new Error('platformWs.request: opts.expectedSucceeded required');
        }
        if (typeof opts.expectedFailed !== 'string' || opts.expectedFailed.length === 0) {
            throw new Error('platformWs.request: opts.expectedFailed required');
        }
        assertEventType(opts.type);
        assertEventType(opts.expectedSucceeded);
        assertEventType(opts.expectedFailed);

        return new Promise<unknown>((resolve, reject) => {
            const queued: QueuedCommand = {
                type: opts.type,
                payload: opts.payload === undefined ? null : opts.payload,
                timeoutMs: opts.timeoutMs,
                expectedSucceeded: opts.expectedSucceeded,
                expectedFailed: opts.expectedFailed,
                causationEventId: opts.causationEventId === undefined || opts.causationEventId === null || opts.causationEventId.length === 0
                    ? null
                    : opts.causationEventId,
                resolve,
                reject,
                expiresAt: Date.now() + PRE_CONNECT_MAX_WAIT_MS,
                preTimeoutHandle: null,
            };

            if (this.isOpen()) {
                _sendRpcNow(queued);
                return;
            }

            if (_intentionalClose || _client?.state === 'disconnected') {
                reject(disconnectedError());
                return;
            }

            queued.preTimeoutHandle = setTimeout(() => {
                const idx = _preConnectQueue.indexOf(queued);
                if (idx >= 0) {
                    _preConnectQueue.splice(idx, 1);
                    queued.reject(connectionTimeout());
                }
            }, PRE_CONNECT_MAX_WAIT_MS);
            _preConnectQueue.push(queued);
        });
    },
};

export function createPlatformWsEffect(): (event: PlatformEvent, ctx: EffectCtx) => Promise<void> {
    return async function wsEffect(event: PlatformEvent, ctx: EffectCtx): Promise<void> {
        if (_ctxRef === null) {
            _ctxRef = ctx;
        }
        switch (event.type) {
            case CoreEvents.AUTH_USER_LOADED:
            case CoreEvents.AUTH_LOGIN_SUCCEEDED:
                _open();
                return;
            case CoreEvents.AUTH_LOGGED_OUT:
            case CoreEvents.AUTH_UNAUTHORIZED:
                _close();
                return;
            default:
                return;
        }
    };
}

export function _setCentrifugeForTests(ctor: CentrifugeCtor, unauthorizedError: typeof UnauthorizedError): void {
    _CentrifugeCtor = ctor;
    _UnauthorizedError = unauthorizedError;
}

export function _resetPlatformWsForTests(): void {
    _close();
    _client = null;
    _connected = false;
    _intentionalClose = false;
    _ctxRef = null;
    _requestSeq = 0;
    _pending.clear();
    _preConnectQueue.length = 0;
    _CentrifugeCtor = Centrifuge;
    _UnauthorizedError = UnauthorizedError;
}
