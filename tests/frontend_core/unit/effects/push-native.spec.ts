import { describe, expect, it } from 'vitest';
import { nativeSubscription } from '@platform/lib/pwa/push-registration.js';

describe('регистрация приложения на платформе', () => {
    it.each([
        ['ios', 'io.linnex.app', 'ios_apns'],
        ['ios', 'io.linnex-agents.app', 'ios_apns'],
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
