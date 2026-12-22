import { Capacitor, registerPlugin, type PluginListenerHandle } from '@capacitor/core';
import { mobileProfile, ownsMobileHost, shellProductKey } from './mobile-product.js';

interface MobileShell {
    timerRegistration?(): Promise<{ activity_token: string; timer_thread: string } | Record<string, never>>;
    clearTimer?(): Promise<void>;
    addListener?(event: 'timerChanged', listener: () => void): Promise<PluginListenerHandle>;
    frame?(options: { id: string }): Promise<void>;
    modal?(options: { open: boolean }): Promise<void>;
    authenticate(options: { url: string }): Promise<{ url: string } | { cancelled: true }>;
}

const capacitorShell = Capacitor.isPluginAvailable('LinnexShell')
    ? registerPlugin<MobileShell>('LinnexShell') : null;

function auroraShell() {
    if (typeof window === 'undefined' || !window.navigator.userAgent.includes(' LinnexAurora/1')) return null;
    const product = mobileProfile(shellProductKey(window.navigator.userAgent));
    if (!product || !ownsMobileHost(product, new URL(location.href))) return null;
    let cancel: (() => void) | undefined;
    const authenticate: MobileShell['authenticate'] = ({ url }) => {
        const target = new URL(url);
        if (target.protocol !== 'https:' || target.username || target.password) throw new Error('Invalid sign-in URL');
        cancel?.();
        return new Promise(resolve => {
            const controller = new AbortController();
            const finish = (result: { url: string } | { cancelled: true }) => {
                controller.abort();
                clearTimeout(timeout);
                cancel = undefined;
                resolve(result);
            };
            cancel = () => finish({ cancelled: true });
            const timeout = setTimeout(cancel, 120000);
            window.addEventListener('pagehide', cancel, { signal: controller.signal });
            window.addEventListener('linnex-login', event => {
                const callback: unknown = (event as CustomEvent).detail;
                if (typeof callback === 'string') finish({ url: callback });
            }, { signal: controller.signal });
            location.assign('linnex-auth:' + encodeURIComponent(target.href));
        });
    };
    return { appId: product.android, authenticate };
}

const aurora = capacitorShell ? null : auroraShell();
export const mobileShell: MobileShell | null = capacitorShell ?? aurora;

let queued = false;
export function reportRenderedRoute(): void {
    if (!mobileShell || queued) return;
    queued = true;
    const frame = () => {
        requestAnimationFrame(() => requestAnimationFrame(() => {
            const id = crypto.randomUUID();
            document.documentElement.dataset.linnexFrame = id;
            performance.mark('linnex.route');
            void mobileShell?.frame?.({ id });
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
    let appId = aurora?.appId;
    if (!appId) {
        const { App } = await import('@capacitor/app');
        appId = (await App.getInfo()).id;
    }
    const verifier = hex(crypto.getRandomValues(new Uint8Array(32)));
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
    return { appId, challenge: hex(new Uint8Array(digest)), verifier };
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
