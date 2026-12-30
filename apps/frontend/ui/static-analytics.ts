/** Статические статьи и справка используют только уже принятое решение посетителя. */
import { storedGrant } from './_helpers/analytics-permission.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { canInjectPublicAnalytics } from './_helpers/cookie-consent-analytics.js';
import { loadPublicSiteBundle, startPublicAnalytics } from './events/resources/public-site-bundle.js';

async function start(): Promise<void> {
    const version = storedGrant()?.version;
    if (!version) return;
    const bundle = await loadPublicSiteBundle('omit');
    if (!isPlainRecord(bundle) || !isPlainRecord(bundle.marketing) || version !== storedGrant()?.version) return;
    if (!canInjectPublicAnalytics({
        hydrated: true,
        analyticsAllowed: true,
        consentTextVersion: version,
        bundleVersion: bundle.cookie_consent_text_version,
        analyticsConfigured: bundle.analytics_configured,
    })) return;
    await startPublicAnalytics(version, bundle.marketing.yandex_metrika_id);
}

// Запрет хранилища, сбой сети и нечитаемая запись не должны мешать чтению статьи.
void start().catch((error: unknown) => window.reportError(error));
