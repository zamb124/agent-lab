import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import billingEn from '../../../../core/i18n/translations/en/billing.json' with { type: 'json' };
import billingRu from '../../../../core/i18n/translations/ru/billing.json' with { type: 'json' };
import networkleEn from '../../../../core/i18n/translations/en/networkle.json' with { type: 'json' };
import networkleRu from '../../../../core/i18n/translations/ru/networkle.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };

export const notebookViewports = [
    { width: 1440, height: 1024, theme: 'light' },
    { width: 390, height: 844, theme: 'dark' },
    { width: 1440, height: 1024, theme: 'dark' },
    { width: 390, height: 844, theme: 'light' },
];

export function seedNetworkle(locale: 'ru' | 'en' = 'en'): void {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations[locale];
    const messages = locale === 'ru'
        ? { networkle: networkleRu, platform: platformRu, billing: billingRu }
        : { networkle: networkleEn, platform: platformEn, billing: billingEn };
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale, bundle: { ...previous, ...messages } },
        { source: 'system' },
    );
    bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'networkle' }, { source: 'system' });
}
