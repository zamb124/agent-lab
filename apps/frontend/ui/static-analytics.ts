/** Статические статьи и справка используют только уже принятое решение посетителя. */
import { storageGetJson } from '@platform/lib/utils/platform-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { canInjectPublicAnalytics } from './_helpers/cookie-consent-analytics.js';
import { injectPublicAnalytics, publicAnalyticsInjected } from './_helpers/public-analytics.js';
import { loadPublicSiteBundle } from './events/resources/public-site-bundle.js';

const consentKey = platformStorageKey('frontend', 'cookie_consent');

function acceptedVersion(): string | null {
    const record = storageGetJson(consentKey);
    if (!isPlainRecord(record) || record.analyticsOffered !== true || record.analyticsAllowed !== true
        || (record.decision !== 'accept_all' && record.decision !== 'custom')
        || typeof record.cookieConsentId !== 'string' || !record.cookieConsentId
        || typeof record.consentTextVersion !== 'string') return null;
    return record.consentTextVersion;
}

async function start(): Promise<void> {
    const version = acceptedVersion();
    if (!version) return;
    const bundle = await loadPublicSiteBundle('omit');
    if (!isPlainRecord(bundle) || !isPlainRecord(bundle.marketing) || version !== acceptedVersion()) return;
    if (!canInjectPublicAnalytics({
        hydrated: true,
        analyticsAllowed: true,
        consentTextVersion: version,
        bundleVersion: bundle.cookie_consent_text_version,
        analyticsConfigured: bundle.analytics_configured,
    })) return;
    injectPublicAnalytics({
        yandexMetrikaId: bundle.marketing.yandex_metrika_id,
        googleTagManagerContainerId: bundle.marketing.google_tag_manager_container_id,
        initialUrl: window.location.href,
    });
}

window.addEventListener('storage', (event) => {
    if ((event.key === null || event.key === consentKey) && publicAnalyticsInjected()) window.location.reload();
});

// Запрет хранилища, сбой сети и нечитаемая запись не должны мешать чтению статьи.
void start().catch((error: unknown) => window.reportError(error));
