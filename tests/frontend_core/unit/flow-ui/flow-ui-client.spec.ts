/**
 * FlowUIClient поверх фейкового A2A-сервера: open/hydrate с пагинацией ListTasks, хвост
 * незавершённого Task (SubscribeToTask с переподключением), ход пользователя (текст и ui-action,
 * очистка правок по первому state-артефакту), отмена, новый контекст, share, dispose.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { FlowUIClient } from '@platform/lib/flow-ui/runtime/flow-ui-client.js';
import type { ClientToolsInterruptWire } from '@platform/lib/flow-ui/runtime/client-tools-interrupt.js';
import { FlowUIStore } from '@platform/lib/flow-ui/runtime/flow-ui-store.js';
import type { FlowUiDocument } from '@platform/lib/flow-ui/runtime/flow-ui-store.js';
import { dig, digOr, prop } from '../../helpers/prop.js';

const CTX = 'context:existing';

const DOCUMENT: FlowUiDocument = {
    start_page_id: 'main',
    pages: [{ page_id: 'main', title: 'Main', blocks: [
        { block_id: 'name', type: 'text_input', field: 'name', label: 'Name', required: true },
        { block_id: 'note', type: 'text_input', field: 'note', label: 'Note', required: false },
    ] }],
};

function interfaceResponse(document: FlowUiDocument = DOCUMENT) {
    return {
        flow_id: 'flow-1',
        branch_id: 'default',
        document,
        viewer: { can_edit_flow: false, can_interact: true, can_share: true, auth_mode: 'platform' },
        look: null,
        capabilities: { cancel: true, files: false, voice: false },
        flow_identity: { title: 'Flow', image_url: null },
    };
}

function jsonResponse(body: unknown, status = 200) {
    return {
        ok: status >= 200 && status < 300,
        status,
        headers: { get: (name: string) => (name.toLowerCase() === 'content-type' ? 'application/json' : null) },
        json: async () => body,
        text: async () => JSON.stringify(body),
    };
}

/** SSE-ответ из кадров; ``hang`` держит соединение открытым до abort — как живой стрим. */
function sseResponse(frames: unknown[], signal: AbortSignal | undefined, { hang = false }: { hang?: boolean } = {}) {
    const encoder = new TextEncoder();
    const queue = frames.map((frame) => encoder.encode(`data: ${JSON.stringify(frame)}\n\n`));
    const reader = {
        read: () => new Promise((resolve, reject) => {
            if (queue.length > 0) { resolve({ done: false, value: queue.shift() }); return; }
            if (!hang) { resolve({ done: true, value: undefined }); return; }
            if (signal === undefined || signal.aborted) { reject(new DOMException('Aborted', 'AbortError')); return; }
            signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
        }),
        cancel: async () => {},
    };
    return {
        ok: true,
        status: 200,
        headers: { get: (name: string) => (name.toLowerCase() === 'content-type' ? 'text/event-stream' : null) },
        body: { getReader: () => reader },
    };
}

function statusFrame(taskId: string, state: string, { message = null, contextId = CTX }: { message?: unknown; contextId?: string | undefined } = {}) {
    const status: Record<string, unknown> = { state };
    if (message !== null) status.message = message;
    return { result: { statusUpdate: { taskId, contextId, status } } };
}

function stateFrame(taskId: string, state: unknown, contextId = CTX) {
    return { result: { artifactUpdate: { taskId, contextId, append: true, lastChunk: false, artifact: { artifactId: 'state', name: 'state', parts: [{ data: state, mediaType: 'application/json' }] } } } };
}

function uiFrame(taskId: string, event: unknown, contextId = CTX) {
    return { result: { artifactUpdate: { taskId, contextId, append: true, lastChunk: false, artifact: { artifactId: 'ui', name: 'ui', parts: [{ data: event, mediaType: 'application/vnd.platform.ui+json' }] } } } };
}

function responseFrame(taskId: string, text: string, contextId = CTX) {
    return { result: { artifactUpdate: { taskId, contextId, append: true, lastChunk: false, artifact: { artifactId: `${taskId}:response`, name: 'response', parts: [{ text }] } } } };
}

function taskSnapshot(taskId: string, state: string, { artifacts = [], metadata = undefined, contextId = CTX, history = [] }: { artifacts?: unknown[]; metadata?: unknown; contextId?: string; history?: unknown[] } = {}) {
    const task: Record<string, unknown> = { id: taskId, contextId, status: { state }, artifacts, history };
    if (metadata !== undefined) task.metadata = metadata;
    return task;
}

/** Первый кадр SendStreamingMessage: SUBMITTED Task с ходом пользователя в history. */
function submittedMessage(params: Record<string, unknown>): Record<string, unknown> {
    const message = prop(params, 'message');
    if (typeof message !== 'object' || message === null) {
        throw new Error('params.message must be an object');
    }
    return message as Record<string, unknown>;
}

function submittedTaskFrame(taskId: string, message: Record<string, unknown>) {
    const history = [{ messageId: message.messageId, role: 'ROLE_USER', taskId, contextId: message.contextId, parts: message.parts }];
    return { result: { task: taskSnapshot(taskId, 'TASK_STATE_SUBMITTED', { contextId: String(prop(message, 'contextId')), history }) } };
}

/** Фейковый A2A-сервер: маршрутизация по JSON-RPC method, журнал вызовов. */
interface RpcCall {
    url: unknown;
    method: string;
    body: { method?: string; params?: Record<string, unknown> } | null;
    rpc: string | null;
    headers: unknown;
    credentials: unknown;
}

type RpcHandler = (params: Record<string, unknown>, init: { method?: string; signal?: AbortSignal; keepalive?: boolean }, body: unknown) => unknown;

function fakeServer() {
    const calls: RpcCall[] = [];
    const handlers: Record<string, RpcHandler> = {
        interface: () => jsonResponse(interfaceResponse()),
        ListTasks: () => jsonResponse({ result: { tasks: [], nextPageToken: '' } }),
        SendStreamingMessage: (_params, init) => sseResponse([], init.signal),
        SubscribeToTask: (_params, init) => sseResponse([], init.signal),
        CancelTask: () => jsonResponse({ result: {} }),
        share: () => jsonResponse({}),
    };
    vi.stubGlobal('fetch', vi.fn(async (url: unknown, init: { method?: string; body?: unknown; signal?: AbortSignal; headers?: unknown; credentials?: unknown } = {}) => {
        const method = init.method || 'GET';
        const body: { method?: string; params?: Record<string, unknown> } | null = typeof init.body === 'string' ? JSON.parse(init.body) as { method?: string; params?: Record<string, unknown> } : null;
        const rpc = body !== null && typeof body.method === 'string' ? body.method : null;
        calls.push({ url, method, body, rpc, headers: init.headers, credentials: init.credentials });
        if (rpc !== null) {
            const handler = handlers[rpc];
            if (handler === undefined) {
                throw new Error(`no rpc handler for ${rpc}`);
            }
            return handler(body?.params ?? {}, init, body);
        }
        if (method === 'GET') {
            const handler = handlers.interface;
            if (handler === undefined) {
                throw new Error('no interface handler');
            }
            return handler({}, init, body);
        }
        if (typeof url === 'string' && url.includes('/api/v1/client-tools/')) {
            const verb = url.slice(url.lastIndexOf('/') + 1);
            const handler = handlers[`client-tools/${verb}`];
            if (handler === undefined) {
                throw new Error(`no client-tools handler for ${verb}`);
            }
            return handler(typeof init.body === 'string' ? JSON.parse(init.body) as Record<string, unknown> : {}, init, body);
        }
        const handler = handlers.share;
        if (handler === undefined) {
            throw new Error('no share handler');
        }
        return handler({}, init, body);
    }));
    return { calls, handlers, rpcCalls: (name: string) => calls.filter((call) => call.rpc === name) };
}

function flush(rounds = 5) {
    let chain = Promise.resolve();
    for (let index = 0; index < rounds; index += 1) chain = chain.then(() => new Promise((resolve) => setTimeout(resolve, 0)));
    return chain;
}

/** Клиенты теста: хвосты Tasks живут в фоне, поэтому каждый клиент гасится после теста. */
const clients: FlowUIClient[] = [];

function createClient(options: Record<string, unknown> = {}) {
    const client = new FlowUIClient({ baseUrl: 'https://p/flows', flowId: 'flow-1', ...options });
    clients.push(client);
    return client;
}

afterEach(() => {
    for (const client of clients.splice(0)) client.dispose();
    vi.unstubAllGlobals();
});

describe('FlowUIClient construction and subscriptions', () => {

    it('derives the A2A endpoint from flow or embed target and normalizes the branch', () => {
        expect(() => Reflect.construct(FlowUIClient, [])).toThrow(/client options required/);
        expect(() => new FlowUIClient({ baseUrl: 'https://p/flows' })).toThrow(/flowId or embedId is required/);
        const byFlow = new FlowUIClient({ baseUrl: 'https://p/flows/', flowId: 'flow-1', branchId: 'base' });
        expect(byFlow.endpoint).toBe('https://p/flows/api/v1/flow-1');
        expect(byFlow.target.branchId).toBe('default');
        expect(byFlow.credentials).toBe('include');
        const byEmbed = new FlowUIClient({ baseUrl: 'https://p/flows', embedId: 'emb 1', branchId: ' sales ', credentials: 'omit' });
        expect(byEmbed.endpoint).toBe('https://p/flows/api/v1/embed/emb%201');
        expect(byEmbed.target.branchId).toBe('sales');
        expect(byEmbed.credentials).toBe('omit');
        const store = new FlowUIStore();
        expect(new FlowUIClient({ baseUrl: 'https://p/flows', flowId: 'f', store }).store).toBe(store);
        expect(Reflect.construct(FlowUIClient, [{ baseUrl: 'https://p/flows', flowId: 'f', store: {} }]).store).toBeInstanceOf(FlowUIStore);
    });

    it('validates event subscriptions and returns an unsubscribe function', () => {
        const client = new FlowUIClient({ baseUrl: 'https://p/flows', flowId: 'f' });
        expect(() => client.on('turn', () => {})).toThrow(/unknown client event "turn"/);
        expect(() => Reflect.apply(client.on, client, ['frame', null])).toThrow(/handler must be a function/);
        const seen: unknown[] = [];
        const off = client.on('state', (state: unknown) => seen.push(state));
        Reflect.apply(prop(client, '_emit') as never, client, ['state', { a: 1 }]);
        off();
        Reflect.apply(prop(client, '_emit') as never, client, ['state', { a: 2 }]);
        expect(seen).toEqual([{ a: 1 }]);
    });

    it('fails closed when getHeaders does not resolve to an object', async () => {
        fakeServer();
        const client = Reflect.construct(FlowUIClient, [{ baseUrl: 'https://p/flows', flowId: 'f', getHeaders: async () => 'Bearer x' }]);
        await expect(client.open()).rejects.toThrow(/getHeaders must resolve to a headers object/);
        const arrayHeaders = Reflect.construct(FlowUIClient, [{ baseUrl: 'https://p/flows', flowId: 'f', getHeaders: () => [] }]);
        await expect(arrayHeaders.open()).rejects.toThrow(/getHeaders must resolve to a headers object/);
    });
});

describe('FlowUIClient.open and hydrate', () => {

    it('creates a fresh context, loads the interface with auth headers and applies a local document', async () => {
        const server = fakeServer();
        const client = createClient({ credentials: 'omit', getHeaders: () => ({ Authorization: 'Bearer t' }) });
        const local = { start_page_id: 'other', pages: [{ page_id: 'other', title: 'Other', blocks: [] }] };
        const store = await client.open({ document: local });
        expect(store).toBe(client.store);
        expect(client.contextId).toMatch(/^context:/);
        expect(prop(store.interface, 'flow_id')).toBe('flow-1');
        expect(store.document).toBe(local);
        expect(store.pageId).toBe('other');
        expect(server.calls).toHaveLength(1);
        expect(server.calls[0]).toMatchObject({ url: 'https://p/flows/api/v1/flow-1/interface', method: 'GET', credentials: 'omit', headers: { Accept: 'application/json', Authorization: 'Bearer t' } });
    });

    it('surfaces interface HTTP errors with status', async () => {
        const server = fakeServer();
        server.handlers.interface = () => jsonResponse({ detail: 'nope' }, 403);
        const client = createClient();
        await expect(client.open()).rejects.toMatchObject({ message: 'flow-ui: interface HTTP 403', status: 403 });
    });

    it('replays an existing context through paginated ListTasks and folds state from every task', async () => {
        const server = fakeServer();
        const pages: Record<string, { tasks: unknown[]; nextPageToken: string }> = {
            '': { tasks: [taskSnapshot('t1', 'TASK_STATE_COMPLETED', { artifacts: [{ artifactId: 'state', name: 'state', parts: [{ data: { a: 1, b: 1 }, mediaType: 'application/json' }] }] })], nextPageToken: 'p2' },
            p2: { tasks: [taskSnapshot('t2', 'TASK_STATE_COMPLETED', { artifacts: [{ artifactId: 'state', name: 'state', parts: [{ data: [{ op: 'replace', path: '/b', value: 2 }], mediaType: 'application/json-patch+json' }] }] })], nextPageToken: '' },
        };
        server.handlers.ListTasks = (params) => jsonResponse({ result: pages[String(params.pageToken)] });
        const client = createClient();
        const tasks: unknown[] = [];
        client.on('task', (task: unknown) => tasks.push(prop(task, 'id')));
        await client.open({ contextId: CTX });
        expect(client.contextId).toBe(CTX);
        expect(server.rpcCalls('ListTasks').map((call) => call.body?.params)).toEqual([
            { contextId: CTX, pageSize: 50, pageToken: '', includeArtifacts: true },
            { contextId: CTX, pageSize: 50, pageToken: 'p2', includeArtifacts: true },
        ]);
        expect(client.store.state).toEqual({ a: 1, b: 2 });
        expect(client.store.activeTaskId).toBe('t2');
        expect(tasks).toEqual(['t1', 't2']);
        expect(server.rpcCalls('SubscribeToTask')).toHaveLength(0);
        expect(client.store.taskRunning).toBe(false);
    });

    it('tails an unfinished last task through SubscribeToTask until it settles', async () => {
        const server = fakeServer();
        server.handlers.ListTasks = () => jsonResponse({ result: { tasks: [taskSnapshot('t1', 'TASK_STATE_WORKING')], nextPageToken: '' } });
        server.handlers.SubscribeToTask = (params, init) => sseResponse([
            responseFrame(String(params.id), 'done'),
            statusFrame(String(params.id), 'TASK_STATE_COMPLETED'),
        ], init.signal);
        const client = createClient();
        await client.open({ contextId: CTX });
        expect(client.store.taskRunning).toBe(true);
        await flush();
        expect(server.rpcCalls('SubscribeToTask').map((call) => call.body?.params)).toEqual([{ id: 't1' }]);
        expect(dig(client.store.task('t1'), 'status', 'state')).toBe('TASK_STATE_COMPLETED');
        expect(prop(client, '_tailAbort')).toBeNull();
        expect(client.store.taskRunning).toBe(false);
    });

    it('does not tail a task waiting for the user, but keeps following operator/oauth/handoff interrupts', async () => {
        const server = fakeServer();
        const waitingForUser = taskSnapshot('t1', 'TASK_STATE_INPUT_REQUIRED');
        server.handlers.ListTasks = () => jsonResponse({ result: { tasks: [waitingForUser], nextPageToken: '' } });
        const client = createClient();
        await client.open({ contextId: CTX });
        await flush();
        expect(server.rpcCalls('SubscribeToTask')).toHaveLength(0);

        const operatorTask = taskSnapshot('t2', 'TASK_STATE_INPUT_REQUIRED', {
            metadata: { platform_interrupt: { question: 'Operator, please', body: { kind: 'operator_task', handoff_mode: 'single_reply', work_item_id: 'wi-1' } } },
        });
        server.handlers.ListTasks = () => jsonResponse({ result: { tasks: [operatorTask], nextPageToken: '' } });
        server.handlers.SubscribeToTask = (params, init) => sseResponse([
            statusFrame(String(params.id), 'TASK_STATE_WORKING'),
            statusFrame(String(params.id), 'TASK_STATE_COMPLETED'),
        ], init.signal);
        const following = createClient();
        await following.open({ contextId: CTX });
        await flush();
        expect(server.rpcCalls('SubscribeToTask').map((call) => call.body?.params)).toEqual([{ id: 't2' }]);
        expect(dig(following.store.task('t2'), 'status', 'state')).toBe('TASK_STATE_COMPLETED');
    });

    it('hydrate requires a context', async () => {
        fakeServer();
        const client = createClient();
        await expect(client.hydrate()).rejects.toThrow(/hydrate requires contextId/);
    });
});

describe('FlowUIClient.send', () => {

    async function openClient(_server: unknown, options: Record<string, unknown> = {}) {
        const client = createClient(options);
        await client.open();
        return client;
    }

    it('streams a text turn, emits frame/state/ui/task events and clears the pending turn', async () => {
        const server = fakeServer();
        server.handlers.SendStreamingMessage = (params, init) => sseResponse([
            submittedTaskFrame('t1', submittedMessage(params)),
            statusFrame('t1', 'TASK_STATE_WORKING', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
            stateFrame('t1', { greeting: 'hi' }, String(prop(submittedMessage(params), 'contextId'))),
            uiFrame('t1', { kind: 'render', slot_id: 'summary', blocks: [{ block_id: 'r1', type: 'text', text: 'Hello' }] }, String(prop(submittedMessage(params), 'contextId'))),
            responseFrame('t1', 'Hello there', String(prop(submittedMessage(params), 'contextId'))),
            statusFrame('t1', 'TASK_STATE_COMPLETED', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
        ], init.signal);
        const client = await openClient(server, { branchId: 'sales', getVariables: async () => ({ lang: 'ru' }) });
        const events: { frame: number; state: unknown[]; ui: unknown[]; task: unknown[]; error: unknown[] } = { frame: 0, state: [], ui: [], task: [], error: [] };
        const frames: unknown[] = [];
        client.on('frame', (frame: unknown) => { events.frame += 1; frames.push(frame); });
        client.on('state', (state: unknown) => events.state.push(state));
        client.on('ui', (event: unknown) => events.ui.push(prop(event, 'kind')));
        client.on('task', (task: unknown) => events.task.push(dig(task, 'status', 'state')));
        client.on('error', (error: unknown) => events.error.push(error));
        const pendingSeen: unknown[] = [];
        client.store.subscribe(() => pendingSeen.push(client.store.pending));

        const task = await client.send({ text: 'hello' });
        if (task === null) {
            throw new Error('send must resolve a task');
        }
        expect(prop(task, 'id')).toBe('t1');
        expect(dig(task, 'status', 'state')).toBe('TASK_STATE_COMPLETED');
        const sent = server.rpcCalls('SendStreamingMessage')[0]?.body;
        if (sent === null || sent === undefined) {
            throw new Error('SendStreamingMessage body required');
        }
        expect(sent.method).toBe('SendStreamingMessage');
        expect(sent.params?.message).toMatchObject({ role: 'ROLE_USER', contextId: client.contextId, parts: [{ text: 'hello' }] });
        expect(dig(sent, 'params', 'metadata')).toEqual({ branch: 'sales', variables: { lang: 'ru' }, client_tools: ['platform_review_tool'] });
        expect(dig(server.rpcCalls('SendStreamingMessage')[0], 'headers', 'Accept')).toBe('text/event-stream');
        expect(events).toMatchObject({ frame: 6, state: [{ greeting: 'hi' }], ui: ['render'], task: ['TASK_STATE_SUBMITTED', 'TASK_STATE_WORKING', 'TASK_STATE_WORKING', 'TASK_STATE_WORKING', 'TASK_STATE_WORKING', 'TASK_STATE_COMPLETED'], error: [] });
        for (const frame of frames) {
            expect(prop(frame, 'result')).toBeTypeOf('object');
        }
        expect(client.store.state).toEqual({ greeting: 'hi' });
        const summaryBlocks = prop(client.store.slots, 'summary');
        if (!Array.isArray(summaryBlocks)) {
            throw new Error('slots.summary must be an array');
        }
        expect(summaryBlocks.map((block: { block_id?: unknown }) => block.block_id)).toEqual(['r1']);
        expect(client.store.pending).toBeNull();
        expect(client.store.streaming).toBe(false);
        expect(client.streaming).toBe(false);
        // Ход был локальным до первого кадра Task, затем pending снят кадром
        expect(pendingSeen).toContainEqual(expect.objectContaining({
            createdTaskId: dig(sent, 'params', 'message', 'taskId'), messageId: dig(sent, 'params', 'message', 'messageId'),
        }));
        expect(server.rpcCalls('SubscribeToTask')).toHaveLength(0);
        // Сообщение пользователя пришло в history Task-снимка: лента не теряет его после отправки
        expect(prop(client.store.task('t1'), 'history')).toEqual([
            expect.objectContaining({ role: 'ROLE_USER', messageId: dig(sent, 'params', 'message', 'messageId'), parts: [{ text: 'hello' }] }),
        ]);
    });

    it('sends a ui action, clears only the acted fields after the first state artifact, and keeps edits when no state arrives', async () => {
        const server = fakeServer();
        server.handlers.SendStreamingMessage = (params, init) => sseResponse([
            submittedTaskFrame('t1', submittedMessage(params)),
            statusFrame('t1', 'TASK_STATE_WORKING', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
            stateFrame('t1', { name: 'Ann' }, String(prop(submittedMessage(params), 'contextId'))),
            statusFrame('t1', 'TASK_STATE_COMPLETED', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
        ], init.signal);
        const client = await openClient(server);
        client.store.setEdit('name', 'Ann');
        client.store.setEdit('note', 'keep me');
        await client.send({ action: { action: 'submit', source: 'btn', fields: { name: 'Ann' }, payload: {} } });
        const sent = dig(server.rpcCalls('SendStreamingMessage')[0], 'body', 'params');
        expect(dig(sent, 'message', 'parts')).toEqual([{ data: { action: 'submit', source: 'btn', fields: { name: 'Ann' }, payload: {} }, mediaType: 'application/vnd.platform.ui-action+json' }]);
        expect(digOr(sent, 'metadata')).toEqual({ client_tools: ['platform_review_tool'] });
        expect(client.store.edits).toEqual({ note: 'keep me' });
        expect(client.store.state).toEqual({ name: 'Ann' });

        server.handlers.SendStreamingMessage = (params, init) => sseResponse([
            submittedTaskFrame('t2', submittedMessage(params)),
            statusFrame('t2', 'TASK_STATE_WORKING', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
            statusFrame('t2', 'TASK_STATE_COMPLETED', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
        ], init.signal);
        client.store.setEdit('name', 'Bob');
        await client.send({ action: { action: 'submit', source: 'btn', fields: { name: 'Bob' } } });
        // Flow не подтвердил state — локальная правка остаётся, пользователь не теряет ввод
        expect(client.store.edits).toEqual({ note: 'keep me', name: 'Bob' });
        expect(client.store.pending).toBeNull();
        await expect(client.send({ text: 'x', action: { action: 'a', source: 'b' } })).rejects.toThrow(/cannot be combined/);
        expect(client.streaming).toBe(false);
    });

    it('rejects a second turn while the first is streaming and lets abortStream end it silently', async () => {
        const server = fakeServer();
        server.handlers.SendStreamingMessage = (params, init) => sseResponse([
            statusFrame('t1', 'TASK_STATE_WORKING', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
        ], init.signal, { hang: true });
        const client = await openClient(server);
        const turn = client.send({ text: 'slow' });
        await vi.waitFor(() => expect(client.store.task('t1')).not.toBeNull());
        expect(client.streaming).toBe(true);
        expect(client.store.streaming).toBe(true);
        expect(client.store.taskRunning).toBe(true);
        await expect(client.send({ text: 'again' })).rejects.toThrow(/a turn is already streaming/);
        client.abortStream();
        const task = await turn;
        if (task === null) {
            throw new Error('turn must resolve a task');
        }
        expect(prop(task, 'id')).toBe('t1');
        expect(client.streaming).toBe(false);
        expect(client.store.error).toBeNull();
        expect(client.store.pending).toBeNull();
        // Task всё ещё выполняется на сервере — клиент дочитывает его хвостом
        await flush();
        expect(server.rpcCalls('SubscribeToTask').map((call) => call.body?.params)).toEqual([{ id: 't1' }]);
        client.dispose();
    });

    it('records transport failures on the store, emits error and rethrows', async () => {
        const server = fakeServer();
        server.handlers.SendStreamingMessage = () => jsonResponse({ detail: 'Insufficient balance' }, 402);
        const client = await openClient(server);
        const errors: unknown[] = [];
        client.on('error', (error: unknown) => errors.push(prop(error, 'message')));
        await expect(client.send({ text: 'pay' })).rejects.toMatchObject({ message: 'Insufficient balance', status: 402 });
        expect(errors).toEqual(['Insufficient balance']);
        expect(prop(client.store.error, 'message')).toBe('Insufficient balance');
        expect(client.store.pending).toBeNull();
        expect(client.store.streaming).toBe(false);
        expect(client.streaming).toBe(false);
    });

    it('continues an interrupted task with taskId and tails a task that is still working after the stream closed', async () => {
        const server = fakeServer();
        server.handlers.SendStreamingMessage = (params, init) => sseResponse([
            submittedTaskFrame('t1', submittedMessage(params)),
            statusFrame('t1', 'TASK_STATE_WORKING', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
        ], init.signal);
        const client = await openClient(server);
        server.handlers.SubscribeToTask = (params, init) => sseResponse([
            statusFrame(String(params.id), 'TASK_STATE_INPUT_REQUIRED', { contextId: client.contextId ?? undefined, message: { messageId: 'q', role: 'ROLE_AGENT', parts: [{ text: 'Your name?' }] } }),
        ], init.signal);
        await client.send({ text: 'start' });
        await flush();
        expect(server.rpcCalls('SubscribeToTask')).toHaveLength(1);
        expect(dig(client.store.task('t1'), 'status', 'state')).toBe('TASK_STATE_INPUT_REQUIRED');
        expect(client.store.taskRunning).toBe(false);

        server.handlers.SendStreamingMessage = (params, init) => sseResponse([
            submittedTaskFrame('t1', submittedMessage(params)),
            statusFrame(String(prop(submittedMessage(params), 'taskId')), 'TASK_STATE_COMPLETED', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
        ], init.signal);
        const sending = client.send({ text: 'Ann', taskId: 't1' });
        expect(client.store.pending?.createdTaskId).toBeNull();
        await sending;
        expect(dig(server.rpcCalls('SendStreamingMessage')[1], 'body', 'params', 'message', 'taskId')).toBe('t1');
        expect(dig(client.store.task('t1'), 'status', 'state')).toBe('TASK_STATE_COMPLETED');
        expect(client.store.orderedTasks().map((task) => task.id)).toEqual(['t1']);
    });
});

describe('FlowUIClient tail, cancel, context and share', () => {

    it('reconnects the tail after a transport error and stops once the task settles', async () => {
        const server = fakeServer();
        let attempt = 0;
        server.handlers.SubscribeToTask = (params, init) => {
            attempt += 1;
            if (attempt === 1) return jsonResponse({ detail: 'gateway hiccup' }, 502);
            return sseResponse([statusFrame(String(params.id), 'TASK_STATE_FAILED')], init.signal);
        };
        server.handlers.ListTasks = () => jsonResponse({ result: { tasks: [taskSnapshot('t1', 'TASK_STATE_WORKING')], nextPageToken: '' } });
        const client = createClient();
        const errors: unknown[] = [];
        client.on('error', (error: unknown) => errors.push(prop(error, 'message')));
        await client.open({ contextId: CTX });
        // Хвост уже поднят hydrate: повторный tail того же Task не открывает второй стрим
        client.tail('t1');
        expect(prop(client, '_tailTaskId')).toBe('t1');
        await flush();
        expect(errors).toEqual(['gateway hiccup']);
        expect(attempt).toBe(1);
        expect(prop(client, '_tailAbort')).not.toBeNull();
        await new Promise((resolve) => setTimeout(resolve, 900));
        expect(attempt).toBe(2);
        expect(dig(client.store.task('t1'), 'status', 'state')).toBe('TASK_STATE_FAILED');
        // Task завершён — хвост отпущен сразу, без паузы переподключения
        expect(prop(client, '_tailAbort')).toBeNull();
        expect(prop(client, '_tailTaskId')).toBe('');
    });

    it('stopTail aborts the subscription and applyFrame is a no-op after dispose', async () => {
        const server = fakeServer();
        server.handlers.ListTasks = () => jsonResponse({ result: { tasks: [taskSnapshot('t1', 'TASK_STATE_WORKING')], nextPageToken: '' } });
        server.handlers.SubscribeToTask = (params, init) => sseResponse([], init.signal, { hang: true });
        const client = createClient();
        await client.open({ contextId: CTX });
        await flush();
        expect(prop(client, '_tailAbort')).not.toBeNull();
        client.tail('t1');
        expect(server.rpcCalls('SubscribeToTask')).toHaveLength(1);
        client.stopTail();
        expect(prop(client, '_tailAbort')).toBeNull();
        await flush();
        expect(server.rpcCalls('SubscribeToTask')).toHaveLength(1);
        client.dispose();
        expect(client.disposed).toBe(true);
        expect(client.applyFrame(statusFrame('t1', 'TASK_STATE_COMPLETED'))).toBeNull();
        expect(dig(client.store.task('t1'), 'status', 'state')).toBe('TASK_STATE_WORKING');
    });

    it('cancels only a running task and folds the CancelTask reply into the store', async () => {
        const server = fakeServer();
        server.handlers.SendStreamingMessage = (params, init) => sseResponse([
            submittedTaskFrame('t1', submittedMessage(params)),
            statusFrame('t1', 'TASK_STATE_WORKING', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
        ], init.signal);
        server.handlers.SubscribeToTask = (params, init) => sseResponse([], init.signal, { hang: true });
        const client = createClient();
        await client.open();
        server.handlers.CancelTask = (params) => jsonResponse({ result: { id: String(params.id), contextId: client.contextId, status: { state: 'TASK_STATE_CANCELED' }, artifacts: [], history: [] } });
        await expect(client.cancel()).rejects.toThrow(/no cancellable task/);
        await client.send({ text: 'go' });
        expect(client.store.taskRunning).toBe(true);
        await client.cancel();
        expect(dig(server.rpcCalls('CancelTask')[0], 'body', 'params')).toEqual({ id: 't1' });
        expect(dig(client.store.task('t1'), 'status', 'state')).toBe('TASK_STATE_CANCELED');
        expect(client.store.taskRunning).toBe(false);
        client.dispose();
    });

    it('resetContext aborts the stream, drops tasks and edits, and issues a different context id', async () => {
        const server = fakeServer();
        server.handlers.SendStreamingMessage = (params, init) => sseResponse([
            statusFrame('t1', 'TASK_STATE_WORKING', { contextId: String(prop(submittedMessage(params), 'contextId')) }),
            stateFrame('t1', { a: 1 }, String(prop(submittedMessage(params), 'contextId'))),
        ], init.signal, { hang: true });
        const client = createClient();
        await client.open();
        const first = client.contextId;
        const turn = client.send({ text: 'x' });
        await flush();
        client.store.setEdit('name', 'draft');
        const second = client.resetContext();
        await turn;
        expect(second).not.toBe(first);
        expect(client.contextId).toBe(second);
        expect(client.store.orderedTasks()).toEqual([]);
        expect(client.store.state).toEqual({});
        expect(client.store.edits).toEqual({});
        expect(client.store.document).toBe(prop(client.store.interface, 'document'));
        expect(client.streaming).toBe(false);
    });

    it('never sends a share grant to the next conversation while headers are resolving', async () => {
        const server = fakeServer();
        const client = createClient();
        await client.open();
        const request = client.createShare();
        client.resetContext();
        await expect(request).rejects.toThrow(/share context changed/);
        expect(server.calls.some(call => call.url === 'https://p/flows/api/v1/flow-ui/shares')).toBe(false);
    });

    it('creates and revokes shares through the flow share collection', async () => {
        const server = fakeServer();
        server.handlers.share = (_params, init) => (init.method === 'POST' ? jsonResponse({ grant_id: 'g1', url: 'https://p/s/g1' }) : jsonResponse({ status: 'deleted', grant_id: 'g1' }));
        const client = createClient({ getHeaders: () => ({ Authorization: 'Bearer t' }) });
        await expect(client.createShare()).rejects.toThrow(/share requires an open context/);
        await client.open();
        const grant = await client.createShare({ permission: 'editor', redactedPaths: ['secret'], expiresInSeconds: 60 });
        expect(grant).toEqual({ grant_id: 'g1', url: 'https://p/s/g1' });
        const created = server.calls.at(-1);
        if (created === undefined) {
            throw new Error('created call required');
        }
        expect(created.method).toBe('POST');
        expect(created.url).toBe('https://p/flows/api/v1/flow-ui/shares');
        expect(created.body).toEqual({ flow_id: 'flow-1', context_id: client.contextId, permission: 'editor', redacted_paths: ['secret'], expires_in_seconds: 60 });
        expect(created.headers).toMatchObject({ 'Content-Type': 'application/json', Authorization: 'Bearer t' });

        await client.revokeShare('g/1');
        expect(server.calls.at(-1)).toMatchObject({ method: 'DELETE', url: 'https://p/flows/api/v1/flow-ui/shares/g%2F1' });
        server.handlers.share = () => jsonResponse({}, 404);
        await expect(client.revokeShare('gone')).resolves.toBeUndefined();
        server.handlers.share = () => jsonResponse({}, 500);
        await expect(client.revokeShare('g1')).rejects.toThrow(/share revoke HTTP 500/);
        await expect(client.createShare()).rejects.toThrow(/share create HTTP 500/);
        await expect(client.revokeShare('')).rejects.toThrow(/grant_id is required/);

        const embed = new FlowUIClient({ baseUrl: 'https://p/flows', embedId: 'e1' });
        await embed.open();
        await expect(embed.createShare()).rejects.toThrow(/share requires flowId/);
    });
});


describe('FlowUIClient client-tools claim choreography', () => {

    function clientToolsInterruptFrame(taskId: string, contextId: string, callId = 'c1', review = false) {
        return statusFrame(taskId, 'TASK_STATE_INPUT_REQUIRED', {
            contextId,
            message: {
                messageId: `int-${callId}`,
                role: 'ROLE_AGENT',
                parts: [{ text: 'working' }],
                metadata: {
                    platform_interrupt: {
                        question: 'Выполнить на компьютере?',
                        body: {
                            kind: 'client_tools',
                            question: 'Выполнить на компьютере?',
                            calls: review ? [{
                                tool_call_id: callId, name: 'platform_review_tool', node_id: 'main',
                                arguments: { decision_id: 'fresh', tool: 'mail_send', fields: { subject: 'Agenda' } },
                            }] : [{ tool_call_id: callId, name: 'local_write', arguments: { path: 'a.txt' }, node_id: 'main', workspace_revision: 'unbound' }],
                        },
                    },
                },
            },
        });
    }

    it.each([true, false])('only sends one current server decision (accept=%s)', async accepted => {
        const server = fakeServer();
        server.handlers.SubscribeToTask = (_params, init) => sseResponse([], init.signal, { hang: true });
        server.handlers.SendStreamingMessage = (params, init) => {
            const message = submittedMessage(params);
            const contextId = String(message.contextId);
            return sseResponse(server.rpcCalls('SendStreamingMessage').length === 1
                ? [submittedTaskFrame('t1', message), clientToolsInterruptFrame('t1', contextId, 'review', true)]
                : [statusFrame('t1', 'TASK_STATE_COMPLETED', { contextId })], init.signal);
        };
        const client = createClient();
        await client.open();
        await client.send({ text: 'send the agenda' });
        expect(client.review?.[0]?.arguments?.tool).toBe('mail_send');
        expect(client.clientToolsWaiting).toBeNull();
        await client.decideReview(['stale'], accepted);
        await client.decideReview([], accepted);
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(1);
        await Promise.all([client.decideReview(['fresh'], accepted), client.decideReview(['fresh'], accepted)]);
        await client.decideReview(['fresh'], accepted);
        const requests = server.rpcCalls('SendStreamingMessage');
        expect(requests).toHaveLength(2);
        const message = dig(requests[1], 'body', 'params', 'message');
        const result = accepted ? { outcome: 'ok', output: 'fresh' } : { outcome: 'rejected' };
        expect(message).toMatchObject({
            taskId: 't1', parts: [{ data: { results: [{ tool_call_id: 'review', ...result }] } }],
        });
        expect(JSON.stringify(message)).not.toContain('Agenda');
        expect(client.review).toBeNull();
        client.dispose();
    });

    function toolRequest(message: Record<string, unknown>, signal: AbortSignal | undefined) {
        return sseResponse([
            submittedTaskFrame('t1', message),
            clientToolsInterruptFrame('t1', String(message.contextId)),
        ], signal);
    }

    function claimResult(granted: boolean) {
        return jsonResponse({ granted, claimed_by: granted ? 'dev-1' : 'other', project_id: null });
    }

    it('leaves desktop calls for the device when the browser offers editor tools', async () => {
        const server = fakeServer();
        server.handlers.SubscribeToTask = (_params, init) => sseResponse([], init.signal, { hang: true });
        server.handlers.SendStreamingMessage = (params, init) => toolRequest(submittedMessage(params), init.signal);
        const client = createClient({ clientTools: {
            deviceName: null, clientToolNames: ['flows_editor_read_interface'],
            execute: async () => { throw new Error('editor must not claim desktop calls'); },
        } });
        await client.open();
        await client.send({ text: 'run on computer' });
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(1);
        expect(client.clientToolsWaiting?.calls[0]?.name).toBe('local_write');
        client.dispose();
    });

    function localTurn() {
        const server = fakeServer();
        server.handlers.SubscribeToTask = (_params, init) => sseResponse([], init.signal, { hang: true });
        const releases: unknown[] = [];
        const stopped: string[] = [];
        let lease: unknown;
        const finish = new AbortController();
        server.handlers['client-tools/claim'] = payload => {
            lease = payload;
            return claimResult(true);
        };
        server.handlers['client-tools/release'] = payload => {
            releases.push(payload);
            return jsonResponse({ released: true });
        };
        server.handlers.SendStreamingMessage = (params, init) =>
            toolRequest(submittedMessage(params), init.signal);
        const client = createClient({ clientTools: {
            deviceName: 'Mac',
            execute: async (_interrupt: unknown, _project: unknown, task: string, id: string) => {
                expect(task).toBe('t1');
                expect(id).toBe(dig(lease, 'lease_id'));
                await new Promise<void>(resolve => finish.signal.addEventListener('abort', () => resolve()));
                return [{ tool_call_id: 'c1', result: 'late result' }];
            },
            cancel: async (id: string) => {
                stopped.push(id);
                finish.abort();
            },
        } });
        return { client, server, releases, stopped, acquired: () => lease };
    }

    it('stops the exact running lease once and waits for the server before showing cancellation', async () => {
        const { client, server, releases, stopped, acquired } = localTurn();
        const ack = new AbortController();
        server.handlers.CancelTask = async () => {
            await new Promise<void>(resolve => ack.signal.addEventListener('abort', () => resolve()));
            return jsonResponse({ result: taskSnapshot('t1', 'TASK_STATE_CANCELED', { contextId: String(client.contextId) }) });
        };
        await client.open();
        const turn = client.send({ text: 'run' });
        await flush();
        expect(client.clientToolsWaiting).toMatchObject({ device: 'Mac', phase: 'executing' });
        expect(client.store.turnActive).toBe(true);
        await expect(client.send({ text: 'racing send' })).rejects.toThrow(/already streaming/);
        const stop = client.cancel();
        await client.cancel();
        await turn;
        expect(stopped).toEqual([dig(acquired(), 'lease_id')]);
        expect(client.store.cancelling).toBe(true);
        expect(client.store.taskCancellable).toBe(true);
        expect(releases).toHaveLength(0);
        await expect(client.send({ text: 'while stopping' })).rejects.toThrow(/already streaming/);
        ack.abort();
        await stop;
        expect(client.store.cancelling).toBe(false);
        expect(client.store.taskCancellable).toBe(false);
        expect(client.store.executingDevice).toBeNull();
        expect(server.rpcCalls('CancelTask')).toHaveLength(1);
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(1);
        expect(releases).toEqual([acquired()]);
    });

    it('can retry a failed cancellation without replaying the native command', async () => {
        const { client, server, releases, stopped, acquired } = localTurn();
        server.handlers.CancelTask = () => jsonResponse({ result: { id: 'different-task' } });
        await client.open();
        const turn = client.send({ text: 'run' });
        await flush();
        await expect(client.cancel()).rejects.toThrow(/requested Task/);
        await turn;
        server.handlers.CancelTask = () => jsonResponse({ result: taskSnapshot('t1', 'TASK_STATE_CANCELED', { contextId: 'wrong-chat' }) });
        await expect(client.cancel()).rejects.toThrow(/requested Task/);
        server.handlers.CancelTask = () => jsonResponse({ result: taskSnapshot('t1', 'TASK_STATE_WORKING', { contextId: String(client.contextId) }) });
        await expect(client.cancel()).rejects.toThrow(/requested Task/);
        client.store.showCancellationFailure('t1', client.store.error);
        expect(client.store.cancellationFailed).toBe(true);
        expect(client.store.cancelling).toBe(false);
        expect(client.store.taskCancellable).toBe(true);
        expect(releases).toEqual([acquired()]);
        server.handlers.CancelTask = () => jsonResponse({ result: taskSnapshot('t1', 'TASK_STATE_CANCELED', { contextId: String(client.contextId) }) });
        await client.cancel();
        expect(stopped).toHaveLength(1);
        expect(client.store.cancellationFailed).toBe(false);
        expect(client.store.error).toBeNull();
        expect(client.store.taskCancellable).toBe(false);
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(1);
    });

    it('does not start work after cancellation while the claim was in flight', async () => {
        const { client, server, stopped, releases } = localTurn();
        const grant = new AbortController();
        server.handlers['client-tools/claim'] = async () => {
            await new Promise<void>(resolve => grant.signal.addEventListener('abort', () => resolve()));
            return claimResult(true);
        };
        server.handlers.CancelTask = () => jsonResponse({ result: taskSnapshot('t1', 'TASK_STATE_CANCELED', { contextId: String(client.contextId) }) });
        await client.open();
        const turn = client.send({ text: 'run' });
        await flush();
        await client.cancel();
        grant.abort();
        await turn;
        expect(stopped).toEqual([]);
        expect(releases).toHaveLength(1);
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(1);
    });

    it('drops the delayed cancellation reply after navigating to another chat', async () => {
        const { client, server, stopped } = localTurn();
        await client.open();
        server.handlers.CancelTask = () => jsonResponse({ result: taskSnapshot('t1', 'TASK_STATE_CANCELED', { contextId: String(client.contextId) }) });
        const turn = client.send({ text: 'run' });
        await flush();
        const stop = client.cancel();
        client.resetContext('other');
        await Promise.all([turn, stop]);
        expect(stopped).toHaveLength(1);
        expect(client.store.task('t1')).toBeNull();
        expect(client.store.executingDevice).toBeNull();
        expect(client.store.cancelling).toBe(false);
    });

    it('leaves long-running renewals to the native command and still cancels that exact lease', async () => {
        const { client, server, stopped, acquired } = localTurn();
        const refresh = vi.fn(() => jsonResponse({ refreshed: false }));
        server.handlers['client-tools/refresh'] = refresh;
        server.handlers.CancelTask = () => jsonResponse({ result: taskSnapshot('t1', 'TASK_STATE_CANCELED', { contextId: String(client.contextId) }) });
        await client.open();
        vi.useFakeTimers();
        try {
            const turn = client.send({ text: 'run' });
            await vi.advanceTimersByTimeAsync(1_200_000);
            expect(refresh).not.toHaveBeenCalled();
            expect(stopped).toEqual([]);
            expect(client.store.executingDevice).toBe('Mac');
            await client.cancel();
            await turn;
            expect(stopped).toEqual([dig(acquired(), 'lease_id')]);
            expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(1);
            expect(vi.getTimerCount()).toBe(0);
        } finally {
            vi.useRealTimers();
        }
    });

    it('does not forward an expired claim to the native command after waking up', async () => {
        const { client, server, releases } = localTurn();
        await client.open();
        vi.useFakeTimers();
        try {
            server.handlers['client-tools/claim'] = () => {
                vi.setSystemTime(Date.now() + 600_000);
                return claimResult(true);
            };
            await client.send({ text: 'run' });
            await vi.advanceTimersByTimeAsync(0);
            expect(releases).toHaveLength(1);
            expect(client.store.executingDevice).toBeNull();
            expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(1);
            expect(server.rpcCalls('SubscribeToTask')).toHaveLength(1);
        } finally {
            vi.useRealTimers();
        }
    });

    it('claims the wave server-side before executing and does not release a completed wave', async () => {
        const server = fakeServer();
        const order: string[] = [];
        server.handlers['client-tools/claim'] = () => {
            order.push('claim');
            return jsonResponse({ granted: true, claimed_by: 'dev-1', project_id: 'project-a' });
        };
        server.handlers['client-tools/release'] = () => {
            order.push('release');
            return jsonResponse({ released: true });
        };
        const executions: string[] = [];
        const clientTools = {
            deviceName: 'dev-1',
            workspaceRevision: () => 'unbound',
            execute: async (interrupt: unknown, projectId: string | null, taskId?: string | null) => {
                expect(interrupt).toMatchObject({ calls: [{ workspace_revision: 'unbound' }] });
                expect(taskId).toBe('t1');
                order.push('execute');
                executions.push(String(projectId));
                return [{ tool_call_id: 'c1', result: 'done' }];
            },
        };
        const client = createClient({ clientTools });
        await client.open();
        server.handlers.SendStreamingMessage = (params, init) => {
            const message = submittedMessage(params);
            if (server.rpcCalls('SendStreamingMessage').length === 1) {
                return toolRequest(message, init.signal);
            }
            return sseResponse([statusFrame(String(message.taskId), 'TASK_STATE_COMPLETED', { contextId: String(message.contextId) })], init.signal);
        };

        await client.send({ text: 'запиши файл' });
        await flush();

        expect(dig(server.rpcCalls('SendStreamingMessage')[0], 'body', 'params', 'metadata', 'workspace_revision')).toBe('unbound');
        expect(order.slice(0, 2)).toEqual(['claim', 'execute']);
        expect(executions).toEqual(['project-a']);
        const claimCalls = server.calls.filter((call) => typeof call.url === 'string' && call.url.includes('client-tools/claim'));
        expect(claimCalls).toHaveLength(1);
        expect(dig(server.rpcCalls('SendStreamingMessage')[1], 'body', 'params', 'message', 'parts'))
            .toMatchObject([{ data: { lease: claimCalls[0]?.body } }]);
        // Результаты уехали вторым ходом в ту же задачу, волна завершена.
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(2);
        expect(dig(server.rpcCalls('SendStreamingMessage')[1], 'body', 'params', 'message', 'taskId')).toBe('t1');
        expect(order).not.toContain('release');
    });

    it.each([
        { granted: false },
        { granted: true },
        { granted: true, project_id: ' ' },
    ])('does not execute a refused or unscoped claim %j', async (claim) => {
        const server = fakeServer();
        server.handlers['client-tools/claim'] = () => jsonResponse(claim);
        let releases = 0;
        server.handlers['client-tools/release'] = () => {
            releases += 1;
            return jsonResponse({ released: true });
        };
        let executed = 0;
        const client = createClient({
            clientTools: {
                deviceName: 'dev-1',
                execute: async () => {
                    executed += 1;
                    return [{ tool_call_id: 'c1', result: 'done' }];
                },
            },
        });
        await client.open();
        server.handlers.SendStreamingMessage = (params, init) => {
            const message = submittedMessage(params);
            return toolRequest(message, init.signal);
        };

        await client.send({ text: 'запиши файл' });
        await flush();

        expect(releases).toBe(claim.granted ? 1 : 0);
        expect(executed).toBe(0);
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(1);
    });

    it('claims every device wave separately when the same Task requests more tools', async () => {
        const server = fakeServer();
        const order: string[] = [];
        const leaseIds = new Set<string>();
        let wave = 0;
        server.handlers['client-tools/claim'] = payload => {
            const id = dig(payload, 'lease_id');
            if (typeof id !== 'string' || !id.trim()) throw new Error('Missing lease ID');
            leaseIds.add(id);
            order.push('claim');
            return claimResult(true);
        };
        const client = createClient({ clientTools: {
            deviceName: 'dev-1',
            workspaceRevision: () => 'unbound',
            execute: async (interrupt: ClientToolsInterruptWire) => {
                const [call] = interrupt.calls;
                if (!call) throw new Error("Expected a device call");
                const id = call.tool_call_id;
                order.push(id);
                return [{ tool_call_id: id, result: 'done' }];
            },
        } });
        await client.open();
        server.handlers.SendStreamingMessage = (params, init) => {
            const contextId = String(submittedMessage(params).contextId);
            wave += 1;
            const event = wave <= 2
                ? clientToolsInterruptFrame('t1', contextId, `c${wave}`)
                : statusFrame('t1', 'TASK_STATE_COMPLETED', { contextId });
            return sseResponse([submittedTaskFrame('t1', submittedMessage(params)), event], init.signal);
        };
        await client.send({ text: 'two steps' });
        expect(order).toEqual(['claim', 'c1', 'claim', 'c2']);
        expect(leaseIds.size).toBe(2);
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(3);
    });

    it('hands off on pagehide once and discards a late IPC response', async () => {
        const page = new EventTarget();
        vi.stubGlobal('addEventListener', page.addEventListener.bind(page));
        vi.stubGlobal('removeEventListener', page.removeEventListener.bind(page));
        const server = fakeServer();
        let acquired: unknown;
        const releases: unknown[] = [];
        server.handlers['client-tools/claim'] = payload => {
            acquired = payload;
            return claimResult(true);
        };
        server.handlers['client-tools/release'] = (payload, init) => {
            expect(init.keepalive).toBe(true);
            releases.push(payload);
            return jsonResponse({ released: true });
        };
        const client = createClient({ clientTools: {
            deviceName: 'dev-1',
            execute: async () => {
                page.dispatchEvent(new Event('pagehide'));
                return [{ tool_call_id: 'c1', result: 'late' }];
            },
        } });
        await client.open();
        server.handlers.SendStreamingMessage = (params, init) =>
            toolRequest(submittedMessage(params), init.signal);
        await client.send({ text: 'сохрани' });
        page.dispatchEvent(new Event('pagehide'));
        expect(dig(acquired, 'lease_id')).toBeTruthy();
        expect(releases).toEqual([acquired]);
        expect(server.rpcCalls('SubscribeToTask')).toHaveLength(0);
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(1);
    });

    it('recovers only a previous window’s lease after a lost release, once and under the same profile', async () => {
        const data = new Map<string, string>();
        vi.stubGlobal('localStorage', {
            getItem: (key: string) => data.get(key) ?? null,
            setItem: (key: string, value: string) => data.set(key, value),
            removeItem: (key: string) => data.delete(key),
        });
        const server = fakeServer();
        const releases: unknown[] = [];
        server.handlers['client-tools/claim'] = () => claimResult(true);
        server.handlers['client-tools/release'] = payload => {
            releases.push(payload);
            if (releases.length === 1) throw new Error('window destroyed');
            return jsonResponse({ released: true });
        };
        const reopen = (scope: string) => createClient({ clientTools: {
            deviceName: 'dev-1', leaseScope: () => scope, execute: async () => [],
        } }).open();
        const client = createClient({ clientTools: {
            deviceName: 'dev-1', leaseScope: () => 'anna',
            execute: async () => {
                await reopen('anna');
                expect(releases).toHaveLength(0);
                throw new Error('offline');
            },
        } });
        await client.open();
        server.handlers.SendStreamingMessage = (params, init) =>
            toolRequest(submittedMessage(params), init.signal);
        expect(await client.send({ text: 'секретное письмо' })).toBeNull();
        await flush();
        expect(server.rpcCalls('SubscribeToTask')).toHaveLength(1);
        expect([...data.values()].join('')).not.toContain('секретное письмо');
        await reopen('boris');
        expect(releases).toHaveLength(1);
        await reopen('anna');
        await reopen('anna');
        expect(releases).toEqual([releases[0], releases[0]]);
        expect(data.size).toBe(0);
    });

    it('releases the claim when execution fails mid-drain', async () => {
        const server = fakeServer();
        server.handlers['client-tools/claim'] = () => claimResult(true);
        const releases: unknown[] = [];
        let survivesReload = false;
        server.handlers['client-tools/release'] = (payload, init) => {
            survivesReload = init.keepalive === true;
            releases.push(payload);
            return jsonResponse({ released: true });
        };
        const client = createClient({
            clientTools: {
                deviceName: 'dev-1',
                execute: async () => {
                    throw new Error('machine died mid-wave');
                },
            },
        });
        await client.open();
        server.handlers.SendStreamingMessage = (params, init) => {
            const message = submittedMessage(params);
            return toolRequest(message, init.signal);
        };

        server.handlers.SubscribeToTask = (_params, init) => sseResponse([], init.signal, { hang: true });
        expect(await client.send({ text: 'запиши файл' })).toBeNull();
        expect(client.store.error).toBeNull();
        await flush();
        expect(server.rpcCalls('SubscribeToTask')).toHaveLength(1);

        // Незавершённый drain отпускает claim: волна parked, её подхватит recovery.
        expect(releases).toHaveLength(1);
        expect(survivesReload).toBe(true);
        expect(dig(releases[0], 'task_id')).toBe('t1');
        expect(dig(releases[0], 'device_name')).toBe('dev-1');
    });

    it.each([false, true])('enforces the tool limit only for an extra wave (extra=%s)', async (extra) => {
        const server = fakeServer();
        server.handlers['client-tools/claim'] = () => {
            throw new Error('claim must not be called for null deviceName');
        };
        let executed = 0;
        const client = createClient({
            maxClientToolRounds: 1,
            clientTools: {
                deviceName: null,
                execute: async () => {
                    executed += 1;
                    return [{ tool_call_id: 'c1', result: 'done' }];
                },
            },
        });
        await client.open();
        server.handlers.SendStreamingMessage = (params, init) => {
            const message = submittedMessage(params);
            if (server.rpcCalls('SendStreamingMessage').length === 1 || extra) {
                return toolRequest(message, init.signal);
            }
            return sseResponse([statusFrame(String(message.taskId), 'TASK_STATE_COMPLETED', { contextId: String(message.contextId) })], init.signal);
        };

        const turn = client.send({ text: 'запиши файл' });
        if (extra) await expect(turn).rejects.toThrow(/rounds exceeded limit 1/);
        else await turn;
        await flush();

        expect(executed).toBe(1);
        expect(server.rpcCalls('SendStreamingMessage')).toHaveLength(2);
    });
});
