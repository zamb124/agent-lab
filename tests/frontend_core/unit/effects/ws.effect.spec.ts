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
