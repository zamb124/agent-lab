/**
 * A2A JSON-RPC and SSE transport for Flow UI plus frame helpers.
 * AbortSignal cancellation is fail-closed for callers, but must not leave
 * uncaught BodyStreamBuffer AbortError when dispose() cancels mid-read.
 */
import { a2aRequestHeaders } from './a2a-codec.js';
import { isPlainRecord } from '../events/payload.js';
import { INTERRUPTED_TASK_STATES, TERMINAL_TASK_STATES } from './constants.js';

export interface A2aFrameEvent extends Record<string, unknown> {
    id?: unknown;
    taskId?: unknown;
    contextId?: unknown;
    status?: unknown;
    metadata?: unknown;
}

export interface A2aUnwrappedFrame {
    frameKind: 'statusUpdate' | 'artifactUpdate' | 'task' | 'message';
    event: A2aFrameEvent;
}

export interface A2aRequestOptions {
    url: string;
    body: unknown;
    headers?: Record<string, string>;
    credentials?: RequestCredentials;
    signal?: AbortSignal | null;
    /** Собрать сырой SSE-текст и вернуть envelope ответа (api-console). */
    captureRaw?: boolean;
}

export interface A2aStreamEnvelope {
    status: number;
    statusText: string;
    headers: Record<string, string>;
    raw: string;
}

export class A2aTransportError extends Error {}
export class A2aRejection extends Error {}

export interface A2aError extends Error {
    status?: number;
    code?: unknown;
    payload?: unknown;
}


/**
 * ``result`` кадра SendStreamingMessage/SubscribeToTask → ``{frameKind, event}``.
 * Кадры: ``statusUpdate``, ``artifactUpdate``, ``task`` (snapshot), ``message``.
 */
function isFrameEvent(value: unknown): value is A2aFrameEvent {
    return isPlainRecord(value);
}

export function unwrapA2aStreamResult(result: unknown): A2aUnwrappedFrame | null {
    if (!isPlainRecord(result)) return null;
    let frame: A2aUnwrappedFrame | null = null;
    for (const frameKind of ['statusUpdate', 'artifactUpdate', 'task', 'message'] as const) {
        if (!(frameKind in result)) continue;
        const event = result[frameKind];
        if (frame !== null || !isFrameEvent(event)) return null;
        frame = { frameKind, event };
    }
    return frame;
}

/** JSON object order may change between Redis delivery and a PostgreSQL replay. */
export function sameJson(left: unknown, right: unknown): boolean {
    if (left === right) return true;
    if (Array.isArray(left) && Array.isArray(right)) {
        return left.length === right.length && left.every((item, index) => sameJson(item, right[index]));
    }
    if (!isPlainRecord(left) || !isPlainRecord(right)) return false;
    const keys = Object.keys(left);
    return keys.length === Object.keys(right).length
        && keys.every(key => Object.hasOwn(right, key) && sameJson(left[key], right[key]));
}

/** One ledger per consumer. Keep owned immutable frames and compare only on replay. */
export class A2aEventLedger {
    private readonly events = new Map<string, A2aUnwrappedFrame>();

    apply<T>(frame: A2aUnwrappedFrame, consume: (frame: A2aUnwrappedFrame) => T): T | undefined {
        const { frameKind, event } = frame;
        const id = isPlainRecord(event.metadata) ? event.metadata.platformEventId : null;
        if (typeof id !== 'string' || !id) return consume(frame);
        const task = frameKind === 'task' ? event.id : event.taskId;
        const key = JSON.stringify([task, id]);
        const prior = this.events.get(key);
        if (prior) {
            if (prior.frameKind !== frameKind || !sameJson(prior.event, event)) {
                throw new Error(`flow-ui: A2A event collision ${id}`);
            }
            return undefined;
        }
        const result = consume(frame);
        this.events.set(key, frame);
        return result;
    }
}

export function resolveA2aTaskId(result: unknown, current: string | null = null): string | null {
    const unwrapped = unwrapA2aStreamResult(result);
    if (!unwrapped) return current;
    const { frameKind, event } = unwrapped;
    const taskId = frameKind === 'task' ? event.id : event.taskId;
    return typeof taskId === 'string' && taskId !== '' ? taskId : current;
}

export function resolveA2aContextId(result: unknown, current: string | null = null): string | null {
    const unwrapped = unwrapA2aStreamResult(result);
    if (!unwrapped) return current;
    const contextId = unwrapped.event.contextId;
    return typeof contextId === 'string' && contextId !== '' ? contextId : current;
}

export function isTerminalTaskState(state: unknown): boolean {
    return typeof state === 'string' && TERMINAL_TASK_STATES.has(state);
}

export function isInterruptedTaskState(state: unknown): boolean {
    return typeof state === 'string' && INTERRUPTED_TASK_STATES.has(state);
}

/** Task больше не стримит: завершён или ждёт ввода/авторизации. */
export function isSettledTaskState(state: unknown): boolean {
    return isTerminalTaskState(state) || isInterruptedTaskState(state);
}

/**
 * @param {unknown} error
 * @returns {error is Error}
 */
export function flowUIIsAbortError(error: unknown): error is Error {
    return isPlainRecord(error) && error.name === 'AbortError';
}

async function responseError(response: Response): Promise<A2aError> {
    const raw = await response.text();
    const payload: { detail?: unknown; error?: { message?: unknown } } | null = raw.trim().startsWith('{') ? JSON.parse(raw) : null;
    const detail = payload?.detail || payload?.error?.message || `HTTP ${response.status}`;
    const rejected = response.status >= 400 && response.status < 500 && response.status !== 408;
    const error: A2aError = rejected ? new A2aRejection(String(detail)) : new Error(String(detail));
    error.status = response.status;
    error.payload = payload;
    return error;
}

function rethrowTransportError(signal: AbortSignal | null | undefined, error: unknown): never {
    if (flowUIIsAbortError(error)) throw error;
    if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
    if (error instanceof TypeError) throw new A2aTransportError(error.message, { cause: error });
    throw error;
}

async function postA2A({ url, body, headers = {}, credentials = 'include', signal }: A2aRequestOptions, stream: boolean) {
    const options = {
        method: 'POST',
        headers: a2aRequestHeaders(headers, { stream }),
        credentials,
        body: JSON.stringify(body),
        signal: signal ?? null,
    };
    const response = await fetch(url, options).catch((error: unknown) => rethrowTransportError(signal, error));
    if (!response.ok) throw await responseError(response);
    return response;
}

export async function sendA2ARequest(options: A2aRequestOptions): Promise<Record<string, unknown>> {
    return readRpcResponse(await postA2A(options, false), options.signal);
}

async function readRpcResponse(response: Response, signal?: AbortSignal | null): Promise<Record<string, unknown>> {
    let parsed: unknown;
    try {
        parsed = await response.json();
    } catch (error) {
        rethrowTransportError(signal, error);
    }
    if (!isPlainRecord(parsed)) {
        throw new Error('flow-ui: A2A response must be an object');
    }
    if (parsed.error) {
        const rpcError = parsed.error;
        if (!isPlainRecord(rpcError)) {
            throw new Error('A2A request failed');
        }
        const message = rpcError.message;
        const error: A2aError = new A2aRejection(typeof message === 'string' && message.length > 0 ? message : 'A2A request failed');
        error.code = rpcError.code;
        error.payload = rpcError;
        throw error;
    }
    return parsed;
}

export function waitForA2aRetry(ms: number, signal: AbortSignal): Promise<void> {
    return new Promise((resolve, reject) => {
        signal.throwIfAborted();
        const timer = setTimeout(() => { signal.removeEventListener('abort', cancel); resolve(); }, ms);
        function cancel() { clearTimeout(timer); reject(signal.reason); }
        signal.addEventListener('abort', cancel, { once: true });
    });
}

export async function consumeA2AStream(
    options: A2aRequestOptions,
    onFrame: (frame: unknown) => void,
): Promise<A2aStreamEnvelope | undefined> {
    if (typeof onFrame !== 'function') throw new Error('flow-ui: onFrame is required');
    const { signal, captureRaw } = options;
    const response = await postA2A(options, true);
    const contentType = response.headers.get('content-type');
    // A JSON-RPC rejection may arrive before the server starts the SSE stream.
    if (contentType?.toLowerCase().includes('application/json')) {
        await readRpcResponse(response, signal);
    }
    if (contentType === null || !contentType.toLowerCase().includes('text/event-stream')) {
        throw new Error('flow-ui: expected A2A text/event-stream response');
    }
    if (!response.body) {
        throw new Error('flow-ui: A2A stream response body is missing');
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let raw = '';
    let readerFailed = false;
    try {
        while (true) {
            let chunk: ReadableStreamReadResult<Uint8Array>;
            try {
                chunk = await reader.read();
            } catch (error) {
                readerFailed = true;
                if (signal?.aborted || flowUIIsAbortError(error)) rethrowTransportError(signal, error);
                throw new A2aTransportError(error instanceof Error ? error.message : String(error), { cause: error });
            }
            const { done, value } = chunk;
            const decoded = decoder.decode(value || new Uint8Array(), { stream: !done });
            buffer += decoded;
            if (captureRaw) raw += decoded;
            const records = buffer.split(/\r?\n\r?\n/);
            const tail = records.pop();
            buffer = tail === undefined ? '' : tail;
            for (const record of records) {
                for (const line of record.split(/\r?\n/)) {
                    if (!line.startsWith('data:')) continue;
                    const data = line.slice(5).trimStart();
                    if (data && data !== '[DONE]') onFrame(JSON.parse(data));
                }
            }
            if (done) break;
        }
    } finally {
        // После ошибки чтения cancel() вернул бы ту же ошибку и скрыл бы исходную.
        if (!readerFailed) await reader.cancel();
    }
    if (!captureRaw) return undefined;
    const responseHeaders: Record<string, string> = {};
    response.headers.forEach((value, key) => {
        responseHeaders[key] = value;
    });
    return { status: response.status, statusText: response.statusText, headers: responseHeaders, raw };
}
