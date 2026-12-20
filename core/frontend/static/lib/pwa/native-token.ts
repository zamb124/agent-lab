import type { PushNotificationsPlugin } from '@capacitor/push-notifications';

/** Only request a token. Subscription and notification delivery are never retried here. */
export async function nativePushToken(push: PushNotificationsPlugin, platform: string): Promise<string> {
    const handles: Array<{ remove(): Promise<void> }> = [];
    const delays = platform === 'android' ? [2000, 5000, 10_000] : [];
    let timer: ReturnType<typeof setTimeout> | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let receive!: (value: string) => void;
    let fail!: (error: Error) => void;
    const token = new Promise<string>((resolve, reject) => { receive = resolve; fail = reject; });
    const unavailable = () => fail(new Error('push registration failed'));
    const register = () => { void push.register().catch(unavailable); };
    try {
        handles.push(await push.addListener('registration', ({ value }) => receive(value)));
        handles.push(await push.addListener('registrationError', ({ error }) => {
            // Play Services may still be connecting on the first boot of a new installation.
            if (!error.includes('SERVICE_NOT_AVAILABLE')) return unavailable();
            if (retry !== undefined) return;
            const delay = delays.shift();
            if (delay === undefined) return fail(new Error('push service unavailable'));
            retry = setTimeout(() => {
                retry = undefined;
                register();
            }, delay);
        }));
        timer = setTimeout(() => fail(new Error('push registration timeout')), platform === 'android' ? 60_000 : 20_000);
        register();
        return await token;
    } finally {
        clearTimeout(timer);
        clearTimeout(retry);
        await Promise.all(handles.map(handle => handle.remove()));
    }
}
