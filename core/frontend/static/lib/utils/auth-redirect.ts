import { mobileChatEntry, mobileChatFor, mobileResumeHash } from './mobile-chat.js';
import { extractSubdomainFromHostname } from './company-host-guard.js';

/** The launcher origin has no company data. Only these two entries can bypass tenant bootstrap. */
export function mobileLauncherTarget(page: URL): string | null {
    if (page.pathname !== '/login' || page.hash !== mobileResumeHash || extractSubdomainFromHostname(page.hostname)) return null;
    const entry = mobileSessionRedirect(page, null, null);
    return entry?.endsWith(mobileResumeHash) ? entry : null;
}

/** Keep the demo company chosen by the server. Never forward a private chat link to it. */
export function demoLoginTarget(page: URL, dashboard: string): string {
    return mobileLauncherTarget(page) === mobileChatEntry ? new URL(mobileChatEntry, dashboard).href : dashboard;
}

/** The login modal and the restored session must agree on the same local destination. */
export function loginReturnPath(page: URL): string | null {
    const raw = page.searchParams.get('redirect_uri');
    if (!raw || !URL.canParse(raw)) return null;
    const target = new URL(raw);
    if (target.origin !== page.origin || target.username || target.password
        || !target.pathname.startsWith('/') || target.pathname.startsWith('//') || target.pathname === '/login') return null;
    return target.pathname + target.search;
}

export function mobileResumeDashboard(page: URL): boolean {
    return page.pathname === '/dashboard' && !page.search && page.hash === mobileResumeHash;
}

/** Only a launcher entry may resume a chat. Explicit links always take precedence. */
export function mobileSessionRedirect(page: URL, userId: unknown, companyId: unknown): string | null {
    const resume = page.hash === mobileResumeHash;
    // The company guard can move the dashboard to a different origin with its own storage.
    if (mobileResumeDashboard(page)) {
        return mobileChatFor(userId, companyId) ? mobileChatEntry : null;
    }
    if (page.pathname !== '/login') return null;
    const target = loginReturnPath(page);
    if (!resume) return target ?? '/dashboard';
    if (page.search) return target === '/flows/' ? mobileChatEntry : target ?? '/dashboard';
    return mobileChatFor(userId, companyId) ? mobileChatEntry : '/dashboard' + mobileResumeHash;
}

/**
 * Редирект на страницу входа (общий для PlatformApp и обработки 401).
 */
export function redirectToLogin() {
    const currentPath = window.location.pathname;
    if (currentPath === '/login' || currentPath === '/frontend/login') {
        return;
    }

    const currentUrl = window.location.href;
    const currentHost = window.location.host;
    const protocol = window.location.protocol;

    const parts = currentHost.split('.');
    const lastSegment = parts[parts.length - 1];
    if (lastSegment === undefined) {
        return;
    }
    let loginHost: string;

    if (lastSegment.includes(':')) {
        const [hostOnly] = lastSegment.split(':');
        if (hostOnly === undefined) {
            return;
        }
        parts[parts.length - 1] = hostOnly;
        const baseDomain = parts.slice(-2).join('.');
        loginHost = `${baseDomain}:8002`;
    } else {
        loginHost = currentHost;
    }

    const loginUrl = `${protocol}//${loginHost}/login?redirect_uri=${encodeURIComponent(currentUrl)}`;
    window.location.href = loginUrl;
}
