import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { nativePushToken } from '@platform/lib/pwa/native-token.js';
import { nativeSubscription } from '@platform/lib/pwa/push-registration.js';

describe('регистрация приложения на платформе', () => {
    it.each([
        ['ios', 'io.linnex.app', 'ios_apns'],
        ['ios', 'io.linnex.agents.app', 'ios_apns'],
        ['android', 'io.linnex.app', 'android_fcm'],
        ['android', 'io.linnex.agents.app', 'android_fcm'],
    ])('%s передаёт идентификатор установки %s только в ключах подписки', (platform, id, transport) => {
        const token = crypto.randomUUID();
        expect(nativeSubscription(platform, id, token)).toEqual({
            transport, endpoint: '', platform: platform + '_native',
            keys: { app_id: id, device_token: token },
        });
    });

    it('не отправляет неполную регистрацию и не выбирает FCM для неизвестной платформы', () => {
        expect(() => nativeSubscription('web', 'io.linnex.app', 'x')).toThrow('unsupported platform');
        expect(() => nativeSubscription('android', '', 'x')).toThrow('missing device identity');
        expect(() => nativeSubscription('ios', 'io.linnex.app', ' ')).toThrow('missing device identity');
    });
});

describe('получение токена устройства', () => {
    beforeEach(() => { vi.useFakeTimers(); });
    afterEach(() => { vi.useRealTimers(); });

    function bridge() {
        type Reply = { value: string; error: string };
        const listeners = new Map<string, (reply: Reply) => void>();
        return {
            register: vi.fn(async () => {}),
            async addListener(name: string, handler: (reply: Reply) => void) {
                listeners.set(name, handler);
                return { async remove() { listeners.delete(name); } };
            },
            listeners,
        };
    }

    it('при потере обратного вызова APNs запрашивает токен повторно для всех ожидающих', async () => {
        const push = bridge();
        const first = nativePushToken(push, 'ios');
        const second = nativePushToken(push, 'ios');
        await vi.advanceTimersByTimeAsync(9_999);
        expect(push.register).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(1);
        expect(push.register).toHaveBeenCalledTimes(2);
        push.listeners.get('registration')!({ value: 'device-token', error: '' });
        await expect(Promise.all([first, second])).resolves.toEqual(['device-token', 'device-token']);
        expect(push.listeners.size).toBe(0);
        expect(vi.getTimerCount()).toBe(0);
    });

    it('сохраняет общий предел 20 секунд и не повторяет явный отказ APNs', async () => {
        const push = bridge();
        const timeout = expect(nativePushToken(push, 'ios')).rejects.toThrow('push registration timeout');
        await vi.advanceTimersByTimeAsync(20_000);
        await timeout;
        expect(push.register).toHaveBeenCalledTimes(2);
        const denied = expect(nativePushToken(push, 'ios')).rejects.toThrow('push registration failed');
        await vi.advanceTimersByTimeAsync(0);
        push.listeners.get('registrationError')!({ value: '', error: 'denied' });
        await denied;
        await vi.advanceTimersByTimeAsync(20_000);
        expect(push.register).toHaveBeenCalledTimes(3);
        expect(push.listeners.size).toBe(0);
    });
});
