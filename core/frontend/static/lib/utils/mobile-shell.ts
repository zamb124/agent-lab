import { Capacitor, registerPlugin, type PluginListenerHandle } from '@capacitor/core';

interface MobileShell {
    timerRegistration(): Promise<{ activity_token: string; timer_thread: string } | Record<string, never>>;
    clearTimer(): Promise<void>;
    addListener(event: 'timerChanged', listener: () => void): Promise<PluginListenerHandle>;
    frame(options: { id: string }): Promise<void>;
    modal(options: { open: boolean }): Promise<void>;
    authenticate(options: { url: string }): Promise<{ url: string } | { cancelled: true }>;
}

export const mobileShell = Capacitor.isPluginAvailable('LinnexShell')
    ? registerPlugin<MobileShell>('LinnexShell') : null;

let queued = false;
export function reportRenderedRoute(): void {
    const shell = mobileShell;
    if (!shell || queued) return;
    queued = true;
    const frame = () => {
        requestAnimationFrame(() => requestAnimationFrame(() => {
            const id = crypto.randomUUID();
            document.documentElement.dataset.linnexFrame = id;
            performance.mark('linnex.route');
            void shell.frame({ id });
        }));
    };
    window.addEventListener('pageshow', event => { if (event.persisted) frame(); });
    frame();
}

function hex(bytes: Uint8Array): string {
    return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
}

export async function prepareMobileLogin() {
    if (!mobileShell) throw new Error('Missing mobile shell');
    const { App } = await import('@capacitor/app');
    const app = await App.getInfo();
    const verifier = hex(crypto.getRandomValues(new Uint8Array(32)));
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
    return { appId: app.id, challenge: hex(new Uint8Array(digest)), verifier };
}

// This is a fixed protocol message. WebViews disagree on the host of non-HTTP schemes.
export function mobileLoginTicket(appId: string, callback: string): string {
    const prefix = appId + '://login?ticket=';
    const ticket = callback.slice(prefix.length);
    if (!callback.startsWith(prefix) || !/^[A-Za-z0-9_-]{43}$/.test(ticket)) {
        throw new Error('Invalid login callback');
    }
    return ticket;
}

export async function openMobileLogin(authUrl: string, login: Awaited<ReturnType<typeof prepareMobileLogin>>) {
    if (!mobileShell) throw new Error('Missing mobile shell');
    const result = await mobileShell.authenticate({ url: authUrl });
    if ('cancelled' in result) return null;
    return { ticket: mobileLoginTicket(login.appId, result.url), verifier: login.verifier };
}
