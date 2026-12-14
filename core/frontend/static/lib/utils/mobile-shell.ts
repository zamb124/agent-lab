import { Capacitor, registerPlugin } from '@capacitor/core';

interface MobileShell {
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

export async function openMobileLogin(authUrl: string, base: string, login: Awaited<ReturnType<typeof prepareMobileLogin>>) {
    if (!mobileShell) throw new Error('Missing mobile shell');
    const result = await mobileShell.authenticate({ url: authUrl });
    if ('cancelled' in result) return false;
    const callback = new URL(result.url);
    const ticket = callback.searchParams.get('ticket');
    if (callback.protocol !== login.appId + ':' || callback.hostname !== 'login'
        || !ticket || !/^[A-Za-z0-9_-]{43}$/.test(ticket)) throw new Error('Invalid login callback');
    const destination = new URL(base + '/api/auth/login/mobile/complete', location.origin);
    if (destination.origin !== location.origin) throw new Error('Invalid login origin');
    const form = document.createElement('form');
    form.method = 'post';
    form.action = destination.href;
    for (const [key, value] of Object.entries({ ticket, verifier: login.verifier })) {
        const input = document.createElement('input');
        input.type = 'hidden';
        input.name = key;
        input.value = value;
        form.appendChild(input);
    }
    document.body.appendChild(form);
    form.submit();
    form.remove();
    return true;
}
