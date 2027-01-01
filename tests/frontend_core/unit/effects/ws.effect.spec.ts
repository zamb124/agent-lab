/**
 * ws.effect: Centrifugo RPC + publication + connect/disconnect lifecycle.
 *
 * Модуль — singleton. Между тестами: _resetPlatformWsForTests().
 */

import { readFileSync } from 'node:fs';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import {
    platformWs,
    createPlatformWsEffect,
    WsTransportError,
    _resetPlatformWsForTests,
    _setCentrifugeForTests,
} from '@platform/lib/events/effects/ws.effect.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { installDomShim } from '../../helpers/dom-shim.js';
import { resetPlatformBusForTests, setPlatformBus } from '@platform/lib/events/bus-singleton.js';
import { buildCtx, buildPlatformBus, type DispatchedRecord } from '../../helpers/bus-fixtures.js';
import type { PlatformEvent } from '@platform/lib/events/contract.js';
import { prop } from '../../helpers/prop.js';
import { collectFactories, type CollectableFactory } from '@platform/lib/events/factories/register.js';
import { flowsResource, flowStoreBundlesOp } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import { sessionsResource } from '../../../../apps/flows/ui/events/resources/sessions.resource.js';
import { workItemCountsOp } from '@platform/lib/events/resources/work-items.resource.js';
import { workQueuesResource } from '@platform/lib/events/resources/work-queues.resource.js';
import { privateWsPayload } from '@platform/lib/events/factories/async-op.js';
import { leadRequestsList } from '../../../../apps/frontend/ui/events/resources/leads.resource.js';
import { syncSupportSearchOp, syncSupportConfirmOp } from '../../../../apps/sync/ui/events/resources/support.resource.js';
import { namespaceIntegrationAuthorizeOp } from '../../../../apps/networkle/ui/events/resources/namespace-integrations.resource.js';
import { personEntitySelfOp } from '../../../../apps/networkle/ui/events/resources/graph.resource.js';
import { channelInvitesGetOp } from '../../../../apps/sync/ui/events/resources/channels.resource.js';

function sessionJwt(userId: string, companyId: string) {
    const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
    const payload = Buffer.from(JSON.stringify({
        user_id: userId,
        company_id: companyId,
        iss: 'platform.session',
        token_type: 'session',
    })).toString('base64url');
    return `${header}.${payload}.sig`;
}

class MockUnauthorizedError extends Error {
    constructor() {
        super('unauthorized');
        this.name = 'UnauthorizedError';
    }
}

type CentrifugeHandler = (data: unknown) => void;

class MockCentrifuge {
    static instances: MockCentrifuge[] = [];

    endpoint: string;
    opts: unknown;
    handlers: Record<string, CentrifugeHandler>;
    state: string;
    rpcCalls: Array<{ method: string; data: Record<string, unknown> }>;

    constructor(endpoint: string, opts: unknown) {
        this.endpoint = endpoint;
        this.opts = opts;
        this.handlers = {};
        this.state = 'disconnected';
        this.rpcCalls = [];
        MockCentrifuge.instances.push(this);
    }

    on(event: string, cb: CentrifugeHandler) {
        this.handlers[event] = cb;
    }

    connect() {
        this.state = 'connected';
        this.handlers.connected?.({});
    }

    disconnect() {
        this.state = 'disconnected';
        this.handlers.disconnected?.({ code: 0, reason: 'client' });
    }

    rpc(method: string, data: Record<string, unknown>) {
        this.rpcCalls.push({ method, data });
        return Promise.resolve({ accepted: true, event_id: data.event_id });
    }

    emitPublication(data: unknown) {
        this.handlers.publication?.({ channel: 'user:u1', data });
    }

    static latest(): MockCentrifuge {
        const inst = MockCentrifuge.instances[MockCentrifuge.instances.length - 1];
        if (!inst) {
            throw new Error('MockCentrifuge: no instances');
        }
        return inst;
    }

    static reset() {
        MockCentrifuge.instances = [];
    }
}

let dom: ReturnType<typeof installDomShim>;

beforeEach(() => {
    dom = installDomShim();
    document.cookie = `auth_token=${sessionJwt('u1', 'c1')}`;
    vi.stubGlobal('fetch', vi.fn(async () => ({
        ok: false,
        status: 404,
        json: async () => ({}),
    })));
    vi.useFakeTimers();
    MockCentrifuge.reset();
    Reflect.apply(_setCentrifugeForTests, null, [MockCentrifuge, MockUnauthorizedError]);
    _resetPlatformWsForTests();
    Reflect.apply(_setCentrifugeForTests, null, [MockCentrifuge, MockUnauthorizedError]);
});
afterEach(() => {
    resetPlatformBusForTests();
    _resetPlatformWsForTests();
    vi.useRealTimers();
    MockCentrifuge.reset();
    dom.uninstall();
});

const ev = (type: string, payload: unknown = null): PlatformEvent => ({
    id: `id_${type}`,
    type,
    payload,
    meta: { ts: 0, source: 'system', causation_id: null, correlation_id: null, trace_id: null },
});

async function _connect(dispatched: DispatchedRecord[] = []) {
    const effect = createPlatformWsEffect();
    await effect(ev(CoreEvents.AUTH_USER_LOADED), buildCtx(() => ({}), dispatched));
    return { effect, ctx: buildCtx(() => ({}), dispatched), dispatched };
}

describe('platformWs.request: contract', () => {
    it('dev, test и Helm принимают один и тот же размер кадра', () => {
        for (const path of [
            'deploy/centrifugo/config.json',
            'deploy/centrifugo/config.test.json',
            'deploy/helm/agent-lab/templates/61-centrifugo/configmap.yaml',
        ]) {
            const config = readFileSync(path, 'utf8');
            expect(config, path).toMatch(/"websocket":\s*\{\s*"message_size_limit":\s*4194304\b/);
        }
    });

    it('отклоняет слишком большой UTF-8 запрос до RPC, следующий запрос работает без reconnect', async () => {
        await _connect();
        const client = MockCentrifuge.latest();
        const command = {
            type: 'svc/cmd/requested', timeoutMs: 20_000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        };
        await expect(platformWs.request({ ...command, payload: 'я'.repeat(2 ** 21) }))
            .rejects.toMatchObject({ code: 'ws_message_too_large' });
        expect(client.rpcCalls).toHaveLength(0);
        expect(fetch).not.toHaveBeenCalled();
        const sent = platformWs.request({ ...command, payload: 'я'.repeat(45_000) });
        expect(client.rpcCalls).toHaveLength(1);
        const id = prop(client.rpcCalls[0]?.data, 'event_id');
        client.emitPublication({ type: command.expectedSucceeded, payload: 1, meta: { causation_id: id } });
        await expect(sent).resolves.toBe(1);
    });

    it('требует opts', () => {
        expect(() => Reflect.apply(platformWs.request, platformWs, [null])).toThrow(/opts/);
    });

    it('требует type, timeoutMs, expectedSucceeded, expectedFailed', () => {
        expect(() => Reflect.apply(platformWs.request, platformWs, [{}])).toThrow(/type/);
        expect(() => Reflect.apply(platformWs.request, platformWs, [{ type: 'a/b/c' }])).toThrow(/timeoutMs/);
        expect(() => Reflect.apply(platformWs.request, platformWs, [{ type: 'a/b/c', timeoutMs: 100 }])).toThrow(/expectedSucceeded/);
        expect(() => Reflect.apply(platformWs.request, platformWs, [{ type: 'a/b/c', timeoutMs: 100, expectedSucceeded: 'a/b/d' }])).toThrow(/expectedFailed/);
    });

    it('валидирует имена событий', () => {
        expect(() => Reflect.apply(platformWs.request, platformWs, [{ type: 'BadName', timeoutMs: 100, expectedSucceeded: 'a/b/c', expectedFailed: 'a/b/d' }])).toThrow();
    });

    it('до connect фрейм откладывается и reject ws_timeout если соединение не появилось', async () => {
        const promise = Reflect.apply(platformWs.request, platformWs, [{
            type: 'svc/cmd/requested', payload: null, timeoutMs: 100,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        }]);
        const expectation = expect(promise).rejects.toMatchObject({ code: 'ws_timeout' });
        await vi.advanceTimersByTimeAsync(15_001);
        await expectation;
    });

    it('после AUTH_LOGGED_OUT pre-connect reject как ws_disconnected', async () => {
        const dispatched: DispatchedRecord[] = [];
        const effect = createPlatformWsEffect();
        const ctx = buildCtx(() => ({}), dispatched);
        await effect(ev(CoreEvents.AUTH_USER_LOADED), ctx);
        await effect(ev(CoreEvents.AUTH_LOGGED_OUT), ctx);
        await expect(Reflect.apply(platformWs.request, platformWs, [{
            type: 'svc/cmd/requested', payload: null, timeoutMs: 100,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        }])).rejects.toMatchObject({ code: 'ws_disconnected' });
    });
});

describe('platformWs.request: pre-connect queue', () => {
    it('при reconnect предыдущая команда сверяется через terminal, новая ждёт соединения один раз', async () => {
        const { dispatched } = await _connect();
        const client = MockCentrifuge.latest();
        const command = {
            type: 'svc/cmd/requested', timeoutMs: 20_000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        };
        const sent = platformWs.request(command);
        const firstId = prop(client.rpcCalls[0]?.data, 'event_id');
        vi.mocked(globalThis.fetch).mockResolvedValueOnce(Response.json({
            type: command.expectedSucceeded, payload: 1, meta: { causation_id: firstId },
        }));
        client.state = 'connecting';
        client.handlers.connecting?.({ reason: 'transport closed' });
        expect(platformWs.isOpen()).toBe(false);
        expect(dispatched.at(-1)?.type).toBe(CoreEvents.WS_CONNECT_REQUESTED);
        expect(dispatched.filter((d) => d.type === CoreEvents.WS_TERMINAL_LOOKUP_STARTED))
            .toMatchObject([{ payload: { type: command.type }, meta: { causation_id: firstId } }]);
        await expect(sent).resolves.toBe(1);
        const waiting = platformWs.request(command);
        await vi.advanceTimersByTimeAsync(7_000);
        expect(client.rpcCalls).toHaveLength(1);
        client.connect();
        expect(client.rpcCalls).toHaveLength(2);
        client.emitPublication({
            type: command.expectedSucceeded, payload: 2,
            meta: { causation_id: prop(client.rpcCalls[1]?.data, 'event_id') },
        });
        await expect(waiting).resolves.toBe(2);
    });

    it('не отправляет просроченную команду при возврате из фоновой вкладки', async () => {
        const waiting = platformWs.request({
            type: 'svc/cmd/requested', timeoutMs: 1000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        });
        const rejection = expect(waiting).rejects.toMatchObject({ code: 'ws_timeout' });
        vi.setSystemTime(Date.now() + 30_000);
        await _connect();
        await rejection;
        expect(MockCentrifuge.latest().rpcCalls).toHaveLength(0);
    });

    it('команда до AUTH_USER_LOADED уходит RPC сразу после connect', async () => {
        const dispatched: DispatchedRecord[] = [];
        const effect = createPlatformWsEffect();
        const ctx = buildCtx(() => ({}), dispatched);

        const promise = platformWs.request({
            type: 'svc/cmd/requested', payload: { x: 1 }, timeoutMs: 1000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        });
        await effect(ev(CoreEvents.AUTH_USER_LOADED), ctx);

        const client = MockCentrifuge.latest();
        expect(client.rpcCalls).toHaveLength(1);
        const sent = client.rpcCalls[0];
        if (sent === undefined) {
            throw new Error('rpcCalls[0] required');
        }
        expect(sent.method).toBe('platform.event');
        expect(sent.data.type).toBe('svc/cmd/requested');
        expect(sent.data.payload).toEqual({ x: 1 });
        expect(sent.data.company_id).toBe('c1');
        expect(prop(sent.data.meta, 'namespace')).toBe('default');
        client.emitPublication({
            event_id: 'e_reply',
            type: 'svc/cmd/succeeded',
            company_id: 'c1',
            payload: { ok: true },
            meta: { ts: 0, source: 'system', causation_id: prop(prop(sent, 'data'), 'event_id') },
        });
        await expect(promise).resolves.toEqual({ ok: true });
    });

    it('несколько pre-connect команд уходят в порядке очереди', async () => {
        const dispatched: DispatchedRecord[] = [];
        const effect = createPlatformWsEffect();
        const ctx = buildCtx(() => ({}), dispatched);

        const p1 = platformWs.request({
            type: 'svc/cmd/requested', payload: { i: 1 }, timeoutMs: 1000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        });
        const p2 = platformWs.request({
            type: 'svc/cmd/requested', payload: { i: 2 }, timeoutMs: 1000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        });
        await effect(ev(CoreEvents.AUTH_USER_LOADED), ctx);

        const client = MockCentrifuge.latest();
        expect(client.rpcCalls).toHaveLength(2);
        expect(prop(client.rpcCalls[0]?.data, 'payload')).toEqual({ i: 1 });
        expect(prop(client.rpcCalls[1]?.data, 'payload')).toEqual({ i: 2 });

        client.emitPublication({
            type: 'svc/cmd/succeeded',
            payload: { n: 1 },
            meta: { causation_id: prop(client.rpcCalls[0]?.data, 'event_id') },
        });
        client.emitPublication({
            type: 'svc/cmd/succeeded',
            payload: { n: 2 },
            meta: { causation_id: prop(client.rpcCalls[1]?.data, 'event_id') },
        });
        await expect(p1).resolves.toEqual({ n: 1 });
        await expect(p2).resolves.toEqual({ n: 2 });
    });
});

describe('platformWs.request: round-trip', () => {
    it('успех → resolve с payload', async () => {
        await _connect();
        const promise = platformWs.request({
            type: 'svc/cmd/requested', payload: { x: 1 }, timeoutMs: 1000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        });
        const client = MockCentrifuge.latest();
        expect(client.rpcCalls).toHaveLength(1);
        const sent = client.rpcCalls[0]?.data;
        if (sent === undefined) {
            throw new Error('rpcCalls[0].data required');
        }
        expect(prop(sent, 'type')).toBe('svc/cmd/requested');
        expect(prop(sent, 'payload')).toEqual({ x: 1 });
        client.emitPublication({
            type: 'svc/cmd/succeeded',
            payload: { ok: true },
            meta: { causation_id: prop(sent, 'event_id') },
        });
        await expect(promise).resolves.toEqual({ ok: true });
    });

    it('failed → reject с WsTransportError', async () => {
        await _connect();
        const promise = Reflect.apply(platformWs.request, platformWs, [{
            type: 'svc/cmd/requested', payload: null, timeoutMs: 1000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        }]);
        const client = MockCentrifuge.latest();
        const sent = client.rpcCalls[0]?.data;
        if (sent === undefined) {
            throw new Error('rpcCalls[0].data required');
        }
        client.emitPublication({
            type: 'svc/cmd/failed',
            payload: { error_code: 'invalid', error_detail: 'bad' },
            meta: { causation_id: prop(sent, 'event_id') },
        });
        await expect(promise).rejects.toMatchObject({ name: 'WsTransportError', code: 'invalid', message: 'invalid' });
    });

    it.each(['ru', 'en'])('показывает модель и статус отказа в %s без сырого ответа', async (locale) => {
        const bus = buildPlatformBus();
        setPlatformBus(bus);
        const platform: unknown = JSON.parse(readFileSync(`core/i18n/translations/${locale}/platform.json`, 'utf8'));
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale, bundle: { platform } });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale });
        await _connect();
        const promise = platformWs.request({
            type: 'networkle/entities/create_requested', payload: {}, timeoutMs: 1000,
            expectedSucceeded: 'networkle/entities/create_succeeded', expectedFailed: 'networkle/entities/create_failed',
        });
        const client = MockCentrifuge.latest();
        client.emitPublication({
            type: 'networkle/entities/create_failed',
            payload: {
                error_code: 'embedding_request_failed',
                error_params: { model: 'qwen/qwen3-embedding-0.6b', status: 403 },
                error_detail: 'private upstream detail',
            },
            meta: { causation_id: client.rpcCalls[0]?.data.event_id },
        });
        await expect(promise).rejects.toMatchObject({
            code: 'embedding_request_failed',
            message: expect.stringContaining('qwen/qwen3-embedding-0.6b'),
        });
        await expect(promise).rejects.toThrow('HTTP 403');
        await expect(promise).rejects.not.toThrow('private upstream detail');
    });

    it('таймаут без terminal → опрос до серверного дедлайна, затем ws_timeout', async () => {
        await _connect();
        const promise = Reflect.apply(platformWs.request, platformWs, [{
            type: 'svc/cmd/requested', payload: null, timeoutMs: 100,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        }]);
        const expectation = expect(promise).rejects.toMatchObject({ code: 'ws_timeout' });
        // terminal lookup 404 → команда ждёт исход до дедлайна сервера
        // (45s), а не фейлится по истечении timeoutMs: иначе повтор
        // оператора порождает дубль мутации.
        await vi.advanceTimersByTimeAsync(50_000);
        await expectation;
        expect(globalThis.fetch).toHaveBeenCalled();
    });

    it('disconnect → исход команды берётся из terminal lookup, не ws_disconnected', async () => {
        await _connect();
        const promise = Reflect.apply(platformWs.request, platformWs, [{
            type: 'svc/cmd/requested', payload: null, timeoutMs: 5000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        }]);
        const client = MockCentrifuge.latest();
        const sent = client.rpcCalls[0]?.data;
        if (sent === undefined) {
            throw new Error('rpcCalls[0].data required');
        }
        vi.mocked(globalThis.fetch).mockResolvedValueOnce({
            ok: true,
            status: 200,
            json: async () => ({
                type: 'svc/cmd/succeeded',
                payload: { ok: true },
                meta: { causation_id: prop(sent, 'event_id') },
            }),
        } as Response);
        client.disconnect();
        await expect(promise).resolves.toEqual({ ok: true });
    });

    it('disconnect без terminal → ws_timeout после дедлайна', async () => {
        await _connect();
        const promise = Reflect.apply(platformWs.request, platformWs, [{
            type: 'svc/cmd/requested', payload: null, timeoutMs: 5000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        }]);
        const client = MockCentrifuge.latest();
        const expectation = expect(promise).rejects.toMatchObject({ code: 'ws_timeout' });
        client.disconnect();
        await vi.advanceTimersByTimeAsync(50_000);
        await expectation;
    });

    it('ошибка rpc → terminal lookup решает исход, не ws_disconnected', async () => {
        await _connect();
        const client = MockCentrifuge.latest();
        let eventId: unknown;
        client.rpc = (method: string, data: Record<string, unknown>) => {
            eventId = data.event_id;
            return Promise.reject(new Error('rpc down'));
        };
        const promise = Reflect.apply(platformWs.request, platformWs, [{
            type: 'svc/cmd/requested', payload: null, timeoutMs: 5000,
            expectedSucceeded: 'svc/cmd/succeeded', expectedFailed: 'svc/cmd/failed',
        }]);
        const expectation = expect(promise).rejects.toMatchObject({ code: 'ws_timeout' });
        void eventId;
        await vi.advanceTimersByTimeAsync(50_000);
        await expectation;
    });
});

async function connectedBus(...factories: CollectableFactory[]) {
    const { slices, effects } = collectFactories(factories);
    const bus = buildPlatformBus(slices);
    setPlatformBus(bus);
    bus.registerEffect(createPlatformWsEffect());
    for (const effect of effects) bus.registerEffect(effect);
    bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'u1', company_id: 'c1' } });
    await vi.advanceTimersByTimeAsync(0);
    const client = MockCentrifuge.latest();
    return { bus, client, drop: () => {
        client.state = 'connecting';
        client.handlers.connecting?.({ reason: 'transport closed' });
    } };
}

describe('восстановление чтений через шину фабрик', () => {
    it('восстанавливает первый экран, даже если connect сам обнаружил просроченную очередь', async () => {
        const { bus, client, drop } = await connectedBus(sessionsResource);
        drop();
        bus.dispatch(sessionsResource.events.LIST_REQUESTED, { limit: 3 });
        await vi.advanceTimersByTimeAsync(0);
        vi.setSystemTime(Date.now() + 30_000);
        client.connect();
        await vi.advanceTimersByTimeAsync(0);
        expect(client.rpcCalls).toMatchObject([{ data: { payload: { limit: 3 } } }]);
    });

    it('сохраняет последние фильтры, отдельные карточки и курсор следующей страницы', async () => {
        const { bus, client, drop } = await connectedBus(leadRequestsList, flowsResource, syncSupportSearchOp);
        bus.dispatch(leadRequestsList.events.LOADED, { items: ['first'], next_cursor: 'more', has_more: true });
        drop();
        bus.dispatch(leadRequestsList.events.LOAD_REQUESTED, { append: true, cursor: 'more', limit: 3 });
        for (const id of ['a', 'b', 'a']) bus.dispatch(flowsResource.events.ITEM_REQUESTED, { flow_id: id });
        for (const text of ['old', 'new']) bus.dispatch(syncSupportSearchOp.events.REQUESTED, { text });
        await vi.advanceTimersByTimeAsync(15_001);
        client.connect();
        await vi.advanceTimersByTimeAsync(0);
        expect(client.rpcCalls).toHaveLength(4);
        expect(client.rpcCalls.map(call => call.data.payload)).toEqual(expect.arrayContaining([
            { flow_id: 'a' }, { flow_id: 'b' }, { text: 'new' }, { cursor: 'more', limit: 3 },
        ]));
        const page = client.rpcCalls.find(call => call.data.type === leadRequestsList.commandType);
        client.emitPublication({
            type: 'frontend/lead_requests/list_succeeded', meta: { causation_id: page?.data.event_id },
            payload: { items: ['second'], next_cursor: null, has_more: false },
        });
        await vi.advanceTimersByTimeAsync(0);
        expect(leadRequestsList.selectors.items(bus.getState())).toEqual(['first', 'second']);
    });

    it('не дублирует ручное обновление, доменную синхронизацию и запросы из очереди транспорта', async () => {
        const { bus, client, drop } = await connectedBus(sessionsResource, workQueuesResource, leadRequestsList);
        drop();
        bus.dispatch(sessionsResource.events.LIST_REQUESTED, { limit: 8 });
        bus.dispatch(workQueuesResource.events.LIST_REQUESTED, null);
        bus.dispatch(leadRequestsList.events.LOAD_REQUESTED, { cursor: 'stale' });
        await vi.advanceTimersByTimeAsync(15_001);
        bus.dispatch(leadRequestsList.events.FILTERS_RESET, null);
        bus.dispatch(sessionsResource.events.LIST_REQUESTED, { limit: 5 });
        await vi.advanceTimersByTimeAsync(0);
        client.connect();
        await vi.advanceTimersByTimeAsync(0);
        expect(client.rpcCalls).toMatchObject([
            { data: { type: sessionsResource.events.LIST_REQUESTED, payload: { limit: 5 } } },
            { data: { type: workQueuesResource.events.LIST_REQUESTED } },
        ]);
    });

    it('учитывает внешнее обновление списка и конкретной карточки во время обрыва', async () => {
        const { bus, client, drop } = await connectedBus(flowsResource);
        const { LIST_REQUESTED, LIST_LOADED, ITEM_REQUESTED, ITEM_LOADED } = flowsResource.events;
        drop();
        bus.dispatch(LIST_REQUESTED, null);
        bus.dispatch(ITEM_REQUESTED, { flow_id: 'a' });
        bus.dispatch(ITEM_REQUESTED, { flow_id: 'b' });
        await vi.advanceTimersByTimeAsync(15_001);
        bus.dispatch(LIST_LOADED, { items: [], total: 0 });
        bus.dispatch(ITEM_LOADED, { item: { flow_id: 'a' } });
        client.connect();
        await vi.advanceTimersByTimeAsync(0);
        expect(client.rpcCalls).toMatchObject([{ data: { type: ITEM_REQUESTED, payload: { flow_id: 'b' } } }]);
    });

    it('не повторяет команды, GET с побочными эффектами, приватные данные и отказ сервера даже с кодом ws_timeout', async () => {
        const { bus, client, drop } = await connectedBus(
            sessionsResource, syncSupportConfirmOp, namespaceIntegrationAuthorizeOp, flowStoreBundlesOp,
            personEntitySelfOp, channelInvitesGetOp,
        );
        bus.dispatch(sessionsResource.events.LIST_REQUESTED, null);
        await vi.advanceTimersByTimeAsync(0);
        client.emitPublication({
            type: 'flows/sessions/list_failed', payload: { error_code: 'ws_timeout' },
            meta: { causation_id: client.rpcCalls[0]?.data.event_id },
        });
        await vi.advanceTimersByTimeAsync(0);
        drop();
        bus.dispatch(namespaceIntegrationAuthorizeOp.events.REQUESTED, {});
        bus.dispatch(personEntitySelfOp.events.REQUESTED, {});
        bus.dispatch(channelInvitesGetOp.events.REQUESTED, { channel_id: 'a' });
        bus.dispatch(flowStoreBundlesOp.events.REQUESTED, privateWsPayload({}, { private: 'once' }));
        bus.dispatch(syncSupportConfirmOp.events.REQUESTED, { thread_id: 't' });
        await vi.advanceTimersByTimeAsync(15_001);
        client.connect();
        await vi.advanceTimersByTimeAsync(0);
        expect(client.rpcCalls).toHaveLength(1);
    });

    it.each([
        CoreEvents.ROUTER_ROUTE_CHANGED, CoreEvents.UI_NAMESPACE_CHANGED,
        CoreEvents.AUTH_COMPANY_SWITCHED, CoreEvents.AUTH_LOGGED_OUT, CoreEvents.AUTH_UNAUTHORIZED,
    ])('сбрасывает ожидание и игнорирует запоздалый отказ после %s', async type => {
        const { bus, client, drop } = await connectedBus(sessionsResource, flowsResource);
        drop();
        bus.dispatch(sessionsResource.events.LIST_REQUESTED, {});
        await vi.advanceTimersByTimeAsync(15_001);
        bus.dispatch(flowsResource.events.LIST_REQUESTED, null);
        await vi.advanceTimersByTimeAsync(0);
        bus.dispatch(type, { pathname: '/other', company_id: 'c2', selection: 'new' });
        await vi.advanceTimersByTimeAsync(15_001);
        if (type === CoreEvents.AUTH_LOGGED_OUT || type === CoreEvents.AUTH_UNAUTHORIZED) {
            bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'u2', company_id: 'c2' } });
        } else {
            client.connect();
        }
        await vi.advanceTimersByTimeAsync(0);
        expect(MockCentrifuge.latest().rpcCalls).toHaveLength(0);
    });

    it('не переносит чтение между выходом и входом в следующую сессию', async () => {
        const { bus } = await connectedBus(sessionsResource);
        bus.dispatch(CoreEvents.AUTH_LOGGED_OUT, null);
        await vi.advanceTimersByTimeAsync(0);
        bus.dispatch(sessionsResource.events.LIST_REQUESTED, null);
        await vi.advanceTimersByTimeAsync(0);
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'u2', company_id: 'c2' } });
        await vi.advanceTimersByTimeAsync(0);
        expect(MockCentrifuge.latest().rpcCalls).toHaveLength(0);
    });

    it('при долгом ответе на запрос из очереди ждёт следующего подключения после отправки', async () => {
        const { bus, client, drop } = await connectedBus(sessionsResource);
        drop();
        bus.dispatch(sessionsResource.events.LIST_REQUESTED, {});
        await vi.advanceTimersByTimeAsync(1);
        client.connect();
        await vi.advanceTimersByTimeAsync(60_001);
        expect(client.rpcCalls).toHaveLength(1);
        drop();
        client.connect();
        await vi.advanceTimersByTimeAsync(0);
        expect(client.rpcCalls).toHaveLength(2);
    });

    it('ждёт завершения terminal lookup, после его таймаута повторяет только чтение', async () => {
        const { bus, client, drop } = await connectedBus(sessionsResource, syncSupportConfirmOp);
        bus.dispatch(sessionsResource.events.LIST_REQUESTED, { limit: 2 });
        bus.dispatch(syncSupportConfirmOp.events.REQUESTED, { thread_id: 't' });
        await vi.advanceTimersByTimeAsync(0);
        drop();
        client.connect();
        await vi.advanceTimersByTimeAsync(44_999);
        expect(client.rpcCalls).toHaveLength(2);
        await vi.advanceTimersByTimeAsync(2);
        expect(client.rpcCalls).toHaveLength(3);
        expect(client.rpcCalls[2]?.data.type).toBe(sessionsResource.events.LIST_REQUESTED);
    });

    it('восстанавливает обзор Flows и счётчик WorkTracker после 15 с без соединения, без повтора создания', async () => {
        const { bus, client, drop } = await connectedBus(flowsResource, sessionsResource, flowStoreBundlesOp, workItemCountsOp);
        drop();
        const first = bus.dispatch(flowsResource.events.LIST_REQUESTED, null);
        bus.dispatch(sessionsResource.events.LIST_REQUESTED, { limit: 8, offset: 0 });
        bus.dispatch(flowStoreBundlesOp.events.REQUESTED, {});
        bus.dispatch(workItemCountsOp.events.REQUESTED, {});
        bus.dispatch(flowsResource.events.CREATE_REQUESTED, { name: 'once' });
        await vi.advanceTimersByTimeAsync(15_001);
        expect(flowsResource.selectors.slice(bus.getState()).error).toBeTruthy();
        expect(client.rpcCalls).toHaveLength(0);
        client.connect();
        await vi.advanceTimersByTimeAsync(0);
        const commands = client.rpcCalls.map(call => call.data);
        expect(commands.map(data => data.type).sort()).toEqual([
            'flows/flows/list_requested', 'flows/flows/store_bundles_requested',
            'flows/sessions/list_requested', 'worktracker/work_items/mine_summary_requested',
        ]);
        expect(commands.find(data => data.type === flowsResource.events.LIST_REQUESTED)?.event_id).not.toBe(first?.id);
        expect(commands.find(data => data.type === sessionsResource.events.LIST_REQUESTED)?.payload).toEqual({ limit: 8, offset: 0 });
        for (const command of commands) {
            const type = String(command.type).replace(/_requested$/, '_succeeded');
            const payload = type === 'worktracker/work_items/mine_summary_succeeded'
                ? { assigned_open_count: 2, queue_inbox_count: 1 }
                : { items: [{ flow_id: 'f', session_id: 's' }], total: 1 };
            client.emitPublication({ type, payload, meta: { causation_id: command.event_id } });
        }
        await vi.advanceTimersByTimeAsync(0);
        expect(flowsResource.selectors.slice(bus.getState())).toMatchObject({ error: null, byId: { f: { flow_id: 'f' } } });
        expect(sessionsResource.selectors.slice(bus.getState()).byId.s).toBeDefined();
        expect(workItemCountsOp.selectors.slice(bus.getState()).total_open_count).toBe(3);
        drop();
        client.connect();
        await vi.advanceTimersByTimeAsync(0);
        expect(client.rpcCalls).toHaveLength(4);
    });
});

describe('ws.effect: push frames', () => {
    it('publication диспатчится в bus', async () => {
        const dispatched: DispatchedRecord[] = [];
        await _connect(dispatched);
        const client = MockCentrifuge.latest();
        client.emitPublication({ type: 'sync/message/created', payload: { id: 'm1' }, meta: {} });
        const pushed = dispatched.find((d) => d.type === 'sync/message/created');
        expect(pushed?.payload).toEqual({ id: 'm1' });
    });

    it('эхо *_requested команды не диспатчится в bus и не дублирует RPC', async () => {
        const dispatched: DispatchedRecord[] = [];
        await _connect(dispatched);
        const promise = platformWs.request({
            type: 'svc/cmd/item_requested', payload: { x: 1 }, timeoutMs: 1000,
            expectedSucceeded: 'svc/cmd/item_succeeded', expectedFailed: 'svc/cmd/item_failed',
        });
        const client = MockCentrifuge.latest();
        const sent = client.rpcCalls[0]?.data;
        if (sent === undefined) {
            throw new Error('rpcCalls[0].data required');
        }
        client.emitPublication({
            event_id: prop(sent, 'event_id'),
            type: 'svc/cmd/item_requested',
            company_id: 'c1',
            payload: prop(sent, 'payload'),
            meta: { ts: 0, source: 'ws', actor_user_id: 'u1', causation_id: prop(sent, 'event_id') },
        });
        expect(dispatched.find((d) => d.type === 'svc/cmd/item_requested')).toBeUndefined();
        expect(client.rpcCalls).toHaveLength(1);
        expect(dispatched.find((d) => d.type === CoreEvents.WS_FRAME_RECEIVED)).toBeDefined();
        client.emitPublication({
            type: 'svc/cmd/item_succeeded',
            payload: { ok: true },
            meta: { causation_id: prop(sent, 'event_id') },
        });
        await expect(promise).resolves.toEqual({ ok: true });
    });

    it('publication с невалидным типом бросает и не попадает в bus', async () => {
        const dispatched: DispatchedRecord[] = [];
        await _connect(dispatched);
        const client = MockCentrifuge.latest();
        expect(() => client.emitPublication({ type: 'NotValid', payload: null })).toThrow(/violates contract/);
        expect(dispatched.find((d) => d.type === 'NotValid')).toBeUndefined();
    });
});

describe('ws.effect: centrifuge url', () => {
    it('*.lvh.me dev-хост идёт напрямую на Centrifugo :8000, не через Granian', async () => {
        window.location.hostname = 'system.lvh.me';
        window.location.host = 'system.lvh.me:8003';
        await _connect();
        const client = MockCentrifuge.latest();
        expect(client.endpoint).toBe('ws://system.lvh.me:8000/connection/websocket');
    });

    it('*.localhost dev-хост идёт напрямую на Centrifugo :8000', async () => {
        window.location.hostname = 'company.localhost';
        window.location.host = 'company.localhost:8003';
        await _connect();
        const client = MockCentrifuge.latest();
        expect(client.endpoint).toBe('ws://company.localhost:8000/connection/websocket');
    });

    it('prod-хост идёт через ingress /realtime/connection/websocket', async () => {
        window.location.hostname = 'system.linnex.io';
        window.location.host = 'system.linnex.io';
        window.location.protocol = 'https:';
        await _connect();
        const client = MockCentrifuge.latest();
        expect(client.endpoint).toBe('wss://system.linnex.io/realtime/connection/websocket');
    });
});

describe('ws.effect: lifecycle', () => {
    it('AUTH_LOGGED_OUT закрывает клиент', async () => {
        const dispatched: DispatchedRecord[] = [];
        const effect = createPlatformWsEffect();
        const ctx = buildCtx(() => ({}), dispatched);
        await effect(ev(CoreEvents.AUTH_USER_LOADED), ctx);
        expect(platformWs.isOpen()).toBe(true);
        await effect(ev(CoreEvents.AUTH_LOGGED_OUT), ctx);
        expect(platformWs.isOpen()).toBe(false);
    });
});
