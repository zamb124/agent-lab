import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { createAuthEffect, CoreAuthEvents } from '@platform/lib/events/effects/auth.effect.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { installFetchMock } from '../../helpers/mock-fetch.js';
import { buildCtx } from '../../helpers/bus-fixtures.js';
import type { PlatformEvent } from '../../../../core/frontend/static/lib/events/contract.js';
import type { DispatchedRecord } from '../../helpers/bus-fixtures.js';
import { prop } from '../../helpers/prop.js';

let fetchMock: ReturnType<typeof installFetchMock>;
beforeEach(() => { fetchMock = installFetchMock(); });
afterEach(() => fetchMock.uninstall());

const ev = (type: string, payload: unknown = null): PlatformEvent => ({ id: `id_${type}`, type, payload, meta: { ts: 0, source: 'local', causation_id: null, correlation_id: null, trace_id: null } });

describe('authEffect: USER_LOAD_REQUESTED', () => {
    it('200 → AUTH_USER_LOADED с user объектом', async () => {
        fetchMock.respondJson('GET', '/svc/api/auth/me', {
            user_id: 'u1',
            name: 'Alice',
            company_id: 'c1',
            roles: ['owner'],
            can_admin: true,
        });
        const dispatched: DispatchedRecord[] = [];
        const effect = createAuthEffect({ baseUrl: '/svc' });
        await effect(ev(CoreAuthEvents.USER_LOAD_REQUESTED), buildCtx(() => ({}), dispatched));
        const loaded = dispatched.find((d) => d.type === CoreEvents.AUTH_USER_LOADED);
        expect(prop(loaded?.payload, 'user')).toMatchObject({
            id: 'u1',
            name: 'Alice',
            company_id: 'c1',
            roles: ['owner'],
            canAdmin: true,
        });
    });

    it('401 → AUTH_UNAUTHORIZED', async () => {
        fetchMock.respondStatus('GET', '/svc/api/auth/me', 401);
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.USER_LOAD_REQUESTED), buildCtx(() => ({}), dispatched));
        const unauth = dispatched.find((d) => d.type === CoreEvents.AUTH_UNAUTHORIZED);
        expect(unauth).toBeTruthy();
    });

    it('500 → AUTH_USER_FAILED', async () => {
        fetchMock.respondStatus('GET', '/svc/api/auth/me', 500);
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.USER_LOAD_REQUESTED), buildCtx(() => ({}), dispatched));
        const failed = dispatched.find((d) => d.type === CoreEvents.AUTH_USER_FAILED);
        expect(prop(failed?.payload, 'message')).toBe('HTTP 500');
    });

    it('nullable-поля null → AUTH_USER_LOADED (str | None на wire)', async () => {
        fetchMock.respondJson('GET', '/svc/api/auth/me', {
            user_id: 'u1',
            name: 'Alice',
            email: null,
            avatar_url: null,
            company_id: 'c1',
            roles: ['owner'],
            can_admin: true,
        });
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.USER_LOAD_REQUESTED), buildCtx(() => ({}), dispatched));
        const loaded = dispatched.find((d) => d.type === CoreEvents.AUTH_USER_LOADED);
        expect(loaded).toBeTruthy();
        expect(prop(prop(loaded?.payload, 'user'), 'user_id')).toBe('u1');
    });

    it('без can_admin → AUTH_USER_FAILED (fail-closed)', async () => {
        fetchMock.respondJson('GET', '/svc/api/auth/me', {
            user_id: 'u1',
            name: 'Alice',
            company_id: 'c1',
            roles: ['owner'],
        });
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.USER_LOAD_REQUESTED), buildCtx(() => ({}), dispatched));
        const failed = dispatched.find((d) => d.type === CoreEvents.AUTH_USER_FAILED);
        expect(prop(failed?.payload, 'message')).toContain('can_admin');
    });
});

describe('authEffect: USER_SILENT_PROBE_REQUESTED', () => {
    it('probe authenticated=true + me 200 → AUTH_USER_LOADED', async () => {
        fetchMock.respondJson('GET', '/svc/api/auth/probe', { authenticated: true });
        fetchMock.respondJson('GET', '/svc/api/auth/me', {
            user_id: 'u1',
            name: 'Alice',
            company_id: 'c1',
            roles: ['owner'],
            can_admin: true,
        });
        const dispatched: DispatchedRecord[] = [];
        const effect = createAuthEffect({ baseUrl: '/svc' });
        await effect(ev(CoreAuthEvents.USER_SILENT_PROBE_REQUESTED), buildCtx(() => ({}), dispatched));
        const loaded = dispatched.find((d) => d.type === CoreEvents.AUTH_USER_LOADED);
        expect(loaded).toBeTruthy();
        expect(prop(loaded?.payload, 'user')).toMatchObject({
            id: 'u1',
            name: 'Alice',
            company_id: 'c1',
            roles: ['owner'],
            canAdmin: true,
        });
    });

    it('probe authenticated=false → AUTH_ASSUMED_ANONYMOUS без запроса /me', async () => {
        fetchMock.respondJson('GET', '/svc/api/auth/probe', { authenticated: false });
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.USER_SILENT_PROBE_REQUESTED), buildCtx(() => ({}), dispatched));
        const assumed = dispatched.find((d) => d.type === CoreEvents.AUTH_ASSUMED_ANONYMOUS);
        const unauthorized = dispatched.find((d) => d.type === CoreEvents.AUTH_UNAUTHORIZED);
        expect(assumed).toBeTruthy();
        expect(unauthorized).toBeFalsy();
    });

    it('probe authenticated=true + me 401 → AUTH_ASSUMED_ANONYMOUS', async () => {
        fetchMock.respondJson('GET', '/svc/api/auth/probe', { authenticated: true });
        fetchMock.respondStatus('GET', '/svc/api/auth/me', 401);
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.USER_SILENT_PROBE_REQUESTED), buildCtx(() => ({}), dispatched));
        expect(dispatched.find((d) => d.type === CoreEvents.AUTH_ASSUMED_ANONYMOUS)).toBeTruthy();
    });

    it('probe 500 → ошибка эффекта без смены auth-состояния', async () => {
        fetchMock.respondStatus('GET', '/svc/api/auth/probe', 500);
        const dispatched: DispatchedRecord[] = [];
        await expect(
            createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.USER_SILENT_PROBE_REQUESTED), buildCtx(() => ({}), dispatched)),
        ).rejects.toMatchObject({ status: 500 });
        expect(dispatched.map(event => event.type)).toEqual([CoreAuthEvents.USER_SILENT_PROBE_FAILED]);
    });
});

describe('authEffect: AUTH_LOGOUT_REQUESTED', () => {
    it('отказ сервера не выводит пользователя из сессии на клиенте', async () => {
        fetchMock.respondStatus('POST', '/svc/api/auth/logout', 500);
        const dispatched: DispatchedRecord[] = [];
        await expect(
            createAuthEffect({ baseUrl: '/svc' })(ev(CoreEvents.AUTH_LOGOUT_REQUESTED), buildCtx(() => ({}), dispatched)),
        ).rejects.toMatchObject({ status: 500 });
        expect(dispatched.find((d) => d.type === CoreEvents.AUTH_LOGGED_OUT)).toBeUndefined();
    });
});

describe('authEffect: AUTH_COMPANY_SWITCH_REQUESTED', () => {
    it('требует company_id', async () => {
        await expect(createAuthEffect({ baseUrl: '/svc' })(
            ev(CoreEvents.AUTH_COMPANY_SWITCH_REQUESTED, {}),
            buildCtx(() => ({}), []),
        )).rejects.toThrow(/company_id/);
    });
});

describe('authEffect: OAUTH_START_REQUESTED', () => {
    it('из Flows отправляет вход через Сбер ID в frontend и сохраняет обратный путь', async () => {
        fetchMock.respondJson('GET', '/frontend/api/auth/login/sber?return_path=%2Fflows', { auth_url: '' });
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/flows' })(
            ev(CoreAuthEvents.OAUTH_START_REQUESTED, { provider: 'sber', return_path: '/flows' }),
            buildCtx(() => ({}), dispatched),
        );
        const failed = dispatched.find((d) => d.type === CoreAuthEvents.OAUTH_FAILED);
        expect(fetchMock.calls.map(({ url }) => url)).toEqual(['/frontend/api/auth/login/sber?return_path=%2Fflows']);
        expect(prop(failed?.payload, 'message')).toMatch(/auth_url/);
    });
});

describe('authEffect: PROVIDERS_LOAD_REQUESTED', () => {
    it('успех → PROVIDERS_LOADED с items', async () => {
        fetchMock.respondJson('GET', '/frontend/api/auth/providers', {
            providers: [{ name: 'google', display_name: 'Google', auth_url: '/api/v1/auth/login/google' }],
        });
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.PROVIDERS_LOAD_REQUESTED), buildCtx(() => ({}), dispatched));
        const loaded = dispatched.find((d) => d.type === CoreAuthEvents.PROVIDERS_LOADED);
        expect(prop(loaded?.payload, 'items')).toEqual([
            { name: 'google', display_name: 'Google', auth_url: '/api/v1/auth/login/google' },
        ]);
    });

    it('ошибка настроек демо завершает запрос отдельным событием', async () => {
        fetchMock.respondStatus('GET', '/svc/api/auth/demo/status', 503);
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.DEMO_STATUS_REQUESTED), buildCtx(() => ({}), dispatched));
        expect(dispatched.map((event) => event.type)).toEqual([CoreAuthEvents.DEMO_STATUS_FAILED]);
    });

    it('пустой список → PROVIDERS_LOAD_FAILED', async () => {
        fetchMock.respondJson('GET', '/frontend/api/auth/providers', { providers: [] });
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.PROVIDERS_LOAD_REQUESTED), buildCtx(() => ({}), dispatched));
        const failed = dispatched.find((d) => d.type === CoreAuthEvents.PROVIDERS_LOAD_FAILED);
        expect(failed).toBeTruthy();
    });

    it('provider без name → PROVIDERS_LOAD_FAILED', async () => {
        fetchMock.respondJson('GET', '/frontend/api/auth/providers', { providers: [{ id: 'google' }] });
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(ev(CoreAuthEvents.PROVIDERS_LOAD_REQUESTED), buildCtx(() => ({}), dispatched));
        const failed = dispatched.find((d) => d.type === CoreAuthEvents.PROVIDERS_LOAD_FAILED);
        expect(failed).toBeTruthy();
        expect(prop(failed?.payload, 'message')).toMatch(/name/);
    });
});

describe('authEffect: SERVICE_ATTRS', () => {
    it('LOAD_REQUESTED → LOADED', async () => {
        fetchMock.respondJson('GET', '/svc/api/auth/me/attrs/frontend', { theme: 'dark' });
        const dispatched: DispatchedRecord[] = [];
        await createAuthEffect({ baseUrl: '/svc' })(
            ev(CoreAuthEvents.SERVICE_ATTRS_LOAD_REQUESTED, { service: 'frontend' }),
            buildCtx(() => ({}), dispatched),
        );
        const loaded = dispatched.find((d) => d.type === CoreAuthEvents.SERVICE_ATTRS_LOADED);
        expect(loaded?.payload).toEqual({ service: 'frontend', attrs: { theme: 'dark' } });
    });

    it('UPDATE_REQUESTED требует service + attrs object', async () => {
        await expect(createAuthEffect({ baseUrl: '/svc' })(
            ev(CoreAuthEvents.SERVICE_ATTRS_UPDATE_REQUESTED, { service: 'x' }),
            buildCtx(() => ({}), []),
        )).rejects.toThrow(/attrs/);
    });
});
