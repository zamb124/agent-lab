import catalog from '../../../../../mobile/config/products.json' with { type: 'json' };

export type MobileProduct = Pick<(typeof catalog)[keyof typeof catalog],
    'android' | 'appStoreId' | 'entry' | 'domains' | 'landing' | 'services' | 'links' | 'icon'>;
export type MobileBrowser = 'safari' | 'ios' | 'android' | 'desktop' | 'shell';

export function mobileBrowser(ua: string, touches: number): MobileBrowser {
    if (/Linnex\/|;\s*wv\)|FBAN|Instagram/.test(ua)) return 'shell';
    if (/Android/i.test(ua)) return 'android';
    if (/iPhone|iPad|iPod/.test(ua) || (ua.includes('Macintosh') && touches > 1)) {
        if (/CriOS|FxiOS|EdgiOS|OPiOS|DuckDuckGo/.test(ua)) return 'ios';
        return /Version\/.+Safari\//.test(ua) ? 'safari' : 'shell';
    }
    return 'desktop';
}

export function ownsMobileHost(profile: MobileProduct, url: URL): boolean {
    return url.protocol === 'https:' && !url.username && !url.password && !url.port
        && profile.domains.some(host => url.hostname === host || url.hostname.endsWith('.' + host));
}

/** Shared by store discovery, app links and native push navigation. */
export function isMobilePaymentPath(pathname: string): boolean {
    try {
        const decoded = decodeURIComponent(pathname).replaceAll('\\', '/');
        return /\/(?:payments?|checkout|topup)(?:\/|$)/i.test(decoded);
    } catch {
        return true;
    }
}

export function shellProductKey(agent: string): string | undefined {
    return agent.match(/\bLinnexProduct\/([a-z0-9_-]+)/)?.[1];
}

export function mobileProfile(key: string | undefined) {
    return Object.entries(catalog).find(([id]) => id === key)?.[1];
}

export function ownsMobileLink(key: string, url: URL): boolean {
    const profile = mobileProfile(key);
    return !!profile && ownsMobileHost(profile, url) && !isMobilePaymentPath(url.pathname) && profile.links.some(root =>
        url.pathname === root || (root !== '/' && url.pathname.startsWith(root + '/')));
}

export function mobilePage(url: URL): MobileProduct | undefined {
    if (url.pathname.includes('//')) return;
    const path = url.pathname.replace(/\/$/, '') || '/';
    const landing = path.replace(/^\/en(?=\/|$)/, '') || '/';
    if (isMobilePaymentPath(path)) return;
    if (/\/(?:api|auth|embed|login|join|invite|share|oauth|preview)(?:\/|$)/.test(path)) return;
    return Object.values(catalog).find(profile => ownsMobileHost(profile, url) && (
        profile.landing.includes(landing) || profile.services.some(root => path === root || path.startsWith(root + '/'))
    ));
}

export function storeLink(profile: MobileProduct, browser: MobileBrowser, stores: string[], installed: boolean): string {
    if (browser === 'ios' && stores.includes('apple')) return 'https://apps.apple.com/app/id' + profile.appStoreId;
    if (browser !== 'android') return '';
    const fallback = stores.includes('play') ? 'https://play.google.com/store/apps/details?id=' + profile.android
        : stores.includes('rustore') ? 'https://www.rustore.ru/catalog/app/' + profile.android : '';
    if (!installed || !fallback) return fallback;
    return 'intent://' + profile.domains[0] + profile.entry + '#Intent;scheme=https;package=' + profile.android
        + ';S.browser_fallback_url=' + encodeURIComponent(fallback) + ';end';
}
