import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { executeServerCommand } from '@web/test-runner-commands';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };

export function seedSyncTranslations() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, sync: syncEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'sync' },
        { source: 'system' },
    );
}

export function shot(stage: Element, path: string) {
    const { x, y, width, height } = stage.getBoundingClientRect();
    return executeServerCommand('review-screenshot', { path, x, y, width, height });
}
