import { platformStorageKey } from '../utils/storage-keys.js';
import { isPlainRecord } from '../events/payload.js';
import { httpRequest } from '../events/http.js';
import { navigateIfChanged } from '../utils/platform-deeplink-paths.js';
import { notificationUrl } from './notification-url.js';

const KEY = platformStorageKey('core', 'push_subscription_id');
const DISABLED = platformStorageKey('core', 'push_disabled');

export function pushSubscriptionId(): string | null {
    return globalThis.window?.localStorage?.getItem(KEY) ?? null;
}

export function pushDisabled(): boolean {
    return globalThis.window?.localStorage?.getItem(DISABLED) === '1';
}

export function forgetPushSubscription(): void {
    globalThis.window?.localStorage?.removeItem(KEY);
}

type Transport = 'ios_apns' | 'android_fcm' | 'web_vapid';

export async function subscribePush(base: string, transport: Transport, platform: string,
    keys: Record<string, string>, endpoint = '') {
    const response = await httpRequest({
        method: 'POST', url: `${base}/api/push/subscribe`,
        body: { transport, endpoint, keys, platform },
    });
    if (!isPlainRecord(response) || typeof response.subscription_id !== 'string' || !response.subscription_id) {
        throw new Error('push: missing subscription_id');
    }
    window.localStorage?.setItem(KEY, response.subscription_id);
    window.localStorage?.removeItem(DISABLED);
    return { transport, subscription_id: response.subscription_id };
}

export async function unsubscribePush(base: string, native: boolean) {
    const id = pushSubscriptionId();
    if (id) {
        await httpRequest({ method: 'DELETE', url: `${base}/api/push/subscriptions/${encodeURIComponent(id)}` });
        forgetPushSubscription();
    }
    window.localStorage?.setItem(DISABLED, '1');
    if (native) {
        const { PushNotifications } = await import('@capacitor/push-notifications');
        await PushNotifications.unregister();
    } else if ('serviceWorker' in navigator) {
        const registration = await navigator.serviceWorker.ready;
        const existing = await registration.pushManager.getSubscription();
        await existing?.unsubscribe();
    }
}

export function nativePushAvailable(platform: string): boolean {
    return platform === 'ios' || (platform === 'android' && navigator.userAgent.includes('LinnexFCM/1'));
}

export function openNotification(data: unknown): void {
    const url = isPlainRecord(data) ? data.url : null;
    navigateIfChanged(notificationUrl(url, window.location.origin));
}

export async function listenForPushActions() {
    const { PushNotifications } = await import('@capacitor/push-notifications');
    await PushNotifications.addListener('pushNotificationActionPerformed', ({ notification }) => {
        openNotification(notification.data);
    });
}

export async function registerNativePush(base: string, platform: string) {
    const { App } = await import('@capacitor/app');
    const { PushNotifications } = await import('@capacitor/push-notifications');
    const app = await App.getInfo();
    let receive!: (token: string) => void;
    let fail!: (error: Error) => void;
    const token = new Promise<string>((resolve, reject) => { receive = resolve; fail = reject; });
    const handles: Array<{ remove(): Promise<void> }> = [];
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
        handles.push(await PushNotifications.addListener('registration', (value) => receive(value.value)));
        handles.push(await PushNotifications.addListener('registrationError', () => fail(new Error('push registration failed'))));
        timer = setTimeout(() => fail(new Error('push registration timeout')), 20_000);
        void PushNotifications.register().catch(() => fail(new Error('push registration failed')));
        return await subscribePush(base, platform === 'ios' ? 'ios_apns' : 'android_fcm',
            platform + '_native', { device_token: await token, app_id: app.id });
    } finally {
        clearTimeout(timer);
        await Promise.all(handles.map((handle) => handle.remove()));
    }
}
