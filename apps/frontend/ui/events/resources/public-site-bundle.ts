import { httpRequest } from '@platform/lib/events/http.js';
import { storedGrant } from '../../_helpers/analytics-permission.js';
import { injectPublicAnalytics, publicAnalyticsInjected } from '../../_helpers/public-analytics.js';

export function loadPublicSiteBundle(credentials: 'same-origin' | 'omit'): Promise<unknown> {
    return httpRequest({ method: 'GET', url: '/frontend/api/public/site-bundle', credentials, referrerPolicy: 'no-referrer' });
}

let lastCheck = '';

/** SPA and static articles must verify the same grant before loading any external code. */
export async function startPublicAnalytics(version: string, counter: unknown): Promise<boolean> {
    const grant = storedGrant();
    if (!grant || grant.version !== version || typeof counter !== 'string' || !/^\d+$/.test(counter)
        || publicAnalyticsInjected()) return false;
    const url = window.location.href;
    const key = JSON.stringify([grant.id, version, counter, url]);
    if (lastCheck === key) return false;
    lastCheck = key;
    let allowed: unknown;
    try {
        allowed = await httpRequest({
            method: 'POST', url: '/frontend/api/public/cookie-consent/check',
            body: { cookie_consent_id: grant.id, consent_text_version: version, counter_id: counter },
            credentials: 'omit', referrerPolicy: 'no-referrer', redirect: 'error',
        });
    } catch {
        // A public page is usable even when the consent journal is offline.
        return false;
    }
    if (allowed !== true || key !== lastCheck || window.location.href !== url || storedGrant()?.id !== grant.id) return false;
    injectPublicAnalytics({ version, yandexMetrikaId: counter, initialUrl: url });
    return publicAnalyticsInjected();
}
