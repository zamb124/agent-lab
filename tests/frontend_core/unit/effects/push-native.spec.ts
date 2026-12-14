import { afterEach, describe, expect, it, vi } from 'vitest';
import { createPwaEffect, PWA_EVENTS } from '@platform/lib/events/effects/pwa.effect.js';
import { CoreEvents, createEvent } from '@platform/lib/events/contract.js';
import { listenForPushActions } from '@platform/lib/pwa/push-registration.js';
import { buildCtx, type DispatchedRecord } from '../../helpers/bus-fixtures.js';

const plugin = vi.hoisted(() => {
    const listeners = new Map<string, (data: unknown) => void>();
    return {
        listeners,
        getInfo: vi.fn(),
        checkPermissions: vi.fn(async () => ({ receive: 'granted' })),
        requestPermissions: vi.fn(async () => ({ receive: 'granted' })),
        addListener: async (name: string, fn: (value: unknown) => void) => {
            listeners.set(name, fn);
            return { remove: async () => { listeners.delete(name); } };
        },
        register: vi.fn(async () => { listeners.get('registration')?.({ value: 'private-token' }); }),
    };
});
vi.mock('@capacitor/app', () => ({ App: { getInfo: plugin.getInfo } }));
vi.mock('@capacitor/push-notifications', () => ({ PushNotifications: plugin }));

afterEach(() => {
    plugin.listeners.clear();
    vi.unstubAllGlobals();
    vi.clearAllMocks();
});

describe('регистрация приложения на платформе', () => {
    it.each([
        ['ios', 'io.linnex-agents.app', 'ios_apns'],
        ['android', 'io.linnex.agents.app', 'android_fcm'],
    ])('%s обновляет подписку после входа без нового запроса разрешения', async (platform, id, transport) => {
        plugin.getInfo.mockResolvedValue({ id });
        vi.stubGlobal('window', { Capacitor: { isNativePlatform: () => true, getPlatform: () => platform } });
        vi.stubGlobal('navigator', { userAgent: 'LinnexFCM/1' });
        const requests: unknown[] = [];
        vi.stubGlobal('fetch', async (_url: string, init: RequestInit) => {
            requests.push(JSON.parse(String(init.body)));
            return Response.json({ success: true, subscription_id: 'device' });
        });
        const effect = createPwaEffect();
        const dispatched: DispatchedRecord[] = [];
        const ctx = buildCtx(() => ({ pwa: {}, auth: { status: 'authenticated' } }), dispatched);
        await effect(createEvent(CoreEvents.AUTH_USER_LOADED), ctx);
        expect(dispatched[0]?.type).toBe(CoreEvents.PWA_PUSH_PERMISSION_REQUESTED);
        await effect(createEvent(CoreEvents.PWA_PUSH_PERMISSION_REQUESTED, dispatched[0]?.payload), ctx);
        expect(dispatched[1]?.type).toBe(PWA_EVENTS.PUSH_SUBSCRIBE_REQUESTED);
        await effect(createEvent(PWA_EVENTS.PUSH_SUBSCRIBE_REQUESTED), ctx);
        expect(plugin.checkPermissions).toHaveBeenCalledOnce();
        expect(plugin.requestPermissions).not.toHaveBeenCalled();
        expect(requests).toEqual([{ transport, endpoint: '', platform: platform + '_native',
            keys: { app_id: id, device_token: 'private-token' } }]);
        expect(dispatched[2]?.payload).toEqual({ subscription_id: 'device', transport });
        expect(plugin.listeners.size).toBe(0);
    });

    it('переход по баннеру открывает сессию из поля url', async () => {
        const assign = vi.fn();
        vi.stubGlobal('window', { location: { origin: 'https://example.org', assign } });
        await listenForPushActions();
        plugin.listeners.get('pushNotificationActionPerformed')?.({ notification: { data: { url: '/flows/42/' } } });
        expect(assign).toHaveBeenCalledWith('https://example.org/flows/42/');
    });
});
