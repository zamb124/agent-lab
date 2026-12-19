import { platformStorageKey } from '../utils/storage-keys.js';
import { isPlainRecord } from '../events/payload.js';
import { httpRequest } from '../events/http.js';
import { navigateIfChanged } from '../utils/platform-deeplink-paths.js';
import type { AuthState } from '../events/reducers/auth.js';
import { notificationPath } from './notification-url.js';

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

type DeviceKeys = { device_token: string; app_id: string };
type Subscription =
    | { transport: 'ios_apns'; platform: 'ios_native'; keys: DeviceKeys; endpoint: '' }
    | { transport: 'android_fcm'; platform: 'android_native'; keys: DeviceKeys; endpoint: '' }
    | { transport: 'web_vapid'; platform: 'web'; keys: { p256dh: string; auth: string }; endpoint: string };

export function nativeSubscription(platform: string, appId: string, token: string): Subscription {
    if (!appId.trim() || !token.trim()) throw new Error('push: missing device identity');
    const keys = { device_token: token, app_id: appId };
    if (platform === 'ios') return { transport: 'ios_apns', platform: 'ios_native', keys, endpoint: '' };
    if (platform === 'android') return { transport: 'android_fcm', platform: 'android_native', keys, endpoint: '' };
    throw new Error('push: unsupported platform');
}

export async function subscribePush(base: string, body: Subscription) {
    const response = await httpRequest({
        method: 'POST', url: `${base}/api/push/subscribe`,
        body,
    });
    if (!isPlainRecord(response) || typeof response.subscription_id !== 'string' || !response.subscription_id) {
        throw new Error('push: missing subscription_id');
    }
    window.localStorage?.setItem(KEY, response.subscription_id);
    window.localStorage?.removeItem(DISABLED);
    return { transport: body.transport, subscription_id: response.subscription_id };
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

export function notificationTarget(data: unknown, auth: AuthState | undefined) {
    if (auth?.status !== 'authenticated' || !isPlainRecord(data)
        || typeof data.recipient_id !== 'string' || !data.recipient_id
        || data.recipient_id !== auth.user?.user_id
        || typeof data.company_id !== 'string' || !data.company_id.trim()) return null;
    const path = notificationPath(data.url, window.location.origin);
    if (!path) return null;
    const company = data.company_id === 'system' ? auth.activeCompanyId : data.company_id;
    return { path, company };
}

export async function listenForPushActions(
    session: () => AuthState | undefined,
    switchCompany: (company: string, path: string) => void,
) {
    const { PushNotifications } = await import('@capacitor/push-notifications');
    await PushNotifications.addListener('pushNotificationActionPerformed', ({ actionId, notification }) => {
        if (actionId !== 'tap') return;
        const auth = session();
        const target = notificationTarget(notification.data, auth);
        if (!target) return;
        if (target.company && target.company !== auth?.activeCompanyId) {
            switchCompany(target.company, target.path);
        } else {
            navigateIfChanged(target.path);
        }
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
        return await subscribePush(base, nativeSubscription(platform, app.id, await token));
    } finally {
        clearTimeout(timer);
        await Promise.all(handles.map((handle) => handle.remove()));
    }
}
