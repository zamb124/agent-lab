import { mobileShell } from '../utils/mobile-shell.js';
import { nativePushToken } from './native-token.js';
import { platformStorageKey } from '../utils/storage-keys.js';
import { isPlainRecord } from '../events/payload.js';
import { httpRequest } from '../events/http.js';
import { navigateIfChanged } from '../utils/platform-deeplink-paths.js';
import type { AuthState, AuthUser } from '../events/reducers/auth.js';
import { isMobilePaymentPath } from '../utils/mobile-product.js';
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

/** A signed-out account must not leave its messages in the system notification center. */
export async function clearDeliveredPush(): Promise<void> {
    if (!nativePushAvailable(capacitorPlatform())) return;
    const { PushNotifications } = await import('@capacitor/push-notifications');
    await Promise.all([
        PushNotifications.removeAllDeliveredNotifications(),
        capacitorPlatform() === 'ios' ? mobileShell?.clearTimer?.() : undefined,
    ]);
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
        await clearDeliveredPush();
        await PushNotifications.unregister();
    } else if ('serviceWorker' in navigator) {
        const registration = await navigator.serviceWorker.ready;
        const existing = await registration.pushManager.getSubscription();
        await existing?.unsubscribe();
    }
}

export function capacitorPlatform(): string {
    if (typeof window === 'undefined' || typeof window.Capacitor === 'undefined') {
        return 'web';
    }
    if (typeof window.Capacitor.getPlatform === 'function') {
        return window.Capacitor.getPlatform();
    }
    return 'web';
}

export function nativePushAvailable(platform: string): boolean {
    return platform === 'ios' || (platform === 'android' && navigator.userAgent.includes('LinnexFCM/1'));
}

interface PushAction {
    actionId: string;
    notification: { data: unknown };
}

export function notificationTarget(action: PushAction, auth: Pick<AuthState, 'status' | 'user' | 'activeCompanyId'> | undefined) {
    const { actionId, notification: { data } } = action;
    if (actionId !== 'tap' && actionId !== 'LINNEX_OPEN' && actionId !== 'LINNEX_OPEN_TRACK') return null;
    if (auth?.status !== 'authenticated' || !isPlainRecord(data)
        || typeof data.recipient_id !== 'string' || !data.recipient_id
        || data.recipient_id !== auth.user?.user_id
        || typeof data.company_id !== 'string' || !data.company_id.trim()) return null;
    const path = notificationPath(data.url, window.location.origin);
    if (!path) return null;
    const {pathname} = new URL(path, window.location.origin);
    if (isMobilePaymentPath(pathname)) return null;
    // The Android tap carries the canonical URL and recipient scope, without a service name.
    const conversation = /^\/sync\/c\/[^/]+\/?$/.test(pathname);
    const company = data.company_id === 'system' && !conversation ? auth.activeCompanyId : data.company_id;
    return { path, company };
}

async function onPushTap(receive: (action: PushAction) => void) {
    const { PushNotifications } = await import('@capacitor/push-notifications');
    const handle = await PushNotifications.addListener('pushNotificationActionPerformed', receive);
    return { handle, plugin: PushNotifications };
}

/** A launcher has no company store. Only the authenticated server response identifies the recipient. */
export async function launchNotification(user: AuthUser): Promise<ReturnType<typeof notificationTarget>> {
    if (!nativePushAvailable(capacitorPlatform())) return null;
    let target: ReturnType<typeof notificationTarget> = null;
    const { handle, plugin } = await onPushTap(action => {
        const destination = notificationTarget(action, {
            status: 'authenticated', user, activeCompanyId: user.company_id ?? null,
        });
        if (destination) target = destination;
    });
    try {
        // Capacitor queues retained actions when the listener is attached. Read the native
        // permission on the same bridge before leaving this document, without prompting.
        if ((await plugin.checkPermissions()).receive !== 'granted') return null;
        return target;
    } finally {
        await handle.remove();
    }
}

export async function listenForPushActions(
    session: () => AuthState | undefined,
    switchCompany: (company: string, path: string) => void,
    refresh: () => void,
) {
    if (capacitorPlatform() === 'ios') {
        await mobileShell?.addListener?.('timerChanged', () => {
            if (session()?.status === 'authenticated' && !pushDisabled()) refresh();
        });
    }
    await onPushTap(action => {
        const auth = session();
        const target = notificationTarget(action, auth);
        if (!target) return;
        if (target.company && target.company !== auth?.activeCompanyId) {
            switchCompany(target.company, target.path);
        } else {
            navigateIfChanged(target.path);
        }
    });
}

export async function registerNativePush(base: string, platform: string, current: () => boolean) {
    const { App } = await import('@capacitor/app');
    const { PushNotifications } = await import('@capacitor/push-notifications');
    const app = await App.getInfo();
    const token = await nativePushToken(PushNotifications, platform);
    const subscription = nativeSubscription(platform, app.id, token);
    if (platform === 'ios' && mobileShell?.timerRegistration) {
        // The server can deploy before a new native app reaches the device.
        const timer = await mobileShell.timerRegistration().catch(() => null);
        if (timer?.activity_token && timer.timer_thread) {
            Object.assign(subscription.keys, { activity_token: timer.activity_token, timer_thread: timer.timer_thread });
        }
    }
    if (!current()) throw new Error('push registration cancelled');
    return subscribePush(base, subscription);
}
