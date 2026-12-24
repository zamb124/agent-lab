import type { PushNotificationsPlugin, RegistrationError, Token } from '@capacitor/push-notifications';

type Listener = ReturnType<PushNotificationsPlugin['addListener']>;
interface Registration {
    register(): Promise<void>;
    addListener(event: 'registration', listener: (token: Token) => void): Listener;
    addListener(event: 'registrationError', listener: (error: RegistrationError) => void): Listener;
}
const pending = new WeakMap<Registration, Promise<string>>();

/** Only request a token. Subscription and notification delivery are never retried here. */
export function nativePushToken(push: Registration, platform: string): Promise<string> {
    const active = pending.get(push);
    if (active) return active;
    const request = registerToken(push, platform).finally(() => pending.delete(push));
    pending.set(push, request);
    return request;
}

async function registerToken(push: Registration, platform: string): Promise<string> {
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
            if (platform !== 'android' || !error.includes('SERVICE_NOT_AVAILABLE')) return unavailable();
            if (retry !== undefined) return;
            const delay = delays.shift();
            if (delay === undefined) return fail(new Error('push service unavailable'));
            retry = setTimeout(() => {
                retry = undefined;
                register();
            }, delay);
        }));
        const deadline = platform === 'android' ? 60_000 : 20_000;
        timer = setTimeout(() => fail(new Error('push registration timeout')), deadline);
        // On iOS register() resolves when the native request is dispatched. If
        // neither delegate callback arrives, request the token once more within the same deadline.
        if (platform === 'ios') retry = setTimeout(register, deadline / 2);
        register();
        return await token;
    } finally {
        clearTimeout(timer);
        clearTimeout(retry);
        await Promise.all(handles.map(handle => handle.remove()));
    }
}
