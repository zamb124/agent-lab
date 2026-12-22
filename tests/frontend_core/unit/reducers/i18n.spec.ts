import { describe, it, expect, vi } from 'vitest';
import { i18nReducer, initialI18nState, I18N_NAMESPACE_SET_REQUESTED } from '@platform/lib/events/reducers/i18n.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { resolveFlowUILocale } from '@platform/lib/flow-ui/utils/text.js';
import { resolveInitialUiLocale, readStoredUiLocale } from '@platform/lib/utils/i18n-initial-locale.js';

import { testEvent as ev } from '../../helpers/bus-fixtures.js';

describe('i18nReducer', () => {
    it('initial: locale из resolveInitialUiLocale, default ns null', () => {
        expect(initialI18nState.locale).toBe(resolveInitialUiLocale());
        expect(initialI18nState.defaultNamespace).toBeNull();
        expect(initialI18nState.translations).toEqual({
            ru: { common: { loading: 'Загрузка...' } },
            en: { common: { loading: 'Loading...' } },
        });
    });

    it('I18N_LOCALE_REQUESTED → loading=true', () => {
        const next = i18nReducer(initialI18nState, ev(CoreEvents.I18N_LOCALE_REQUESTED, { locale: 'en' }));
        expect(next.loading).toBe(true);
        expect(next.error).toBeNull();
    });

    it('I18N_LOCALE_LOADED кеширует bundle', () => {
        const next = i18nReducer(initialI18nState, ev(CoreEvents.I18N_LOCALE_LOADED, { locale: 'en', bundle: { hello: 'Hello' } }));
        expect(next.translations.en).toEqual({ hello: 'Hello' });
        expect(next.loading).toBe(false);
    });

    it('I18N_LOCALE_LOADED без locale/bundle — no-op', () => {
        expect(i18nReducer(initialI18nState, ev(CoreEvents.I18N_LOCALE_LOADED, { locale: 'en' }))).toBe(initialI18nState);
        expect(i18nReducer(initialI18nState, ev(CoreEvents.I18N_LOCALE_LOADED, { bundle: {} }))).toBe(initialI18nState);
    });

    it('I18N_LOCALE_CHANGED меняет locale + ns', () => {
        const next = i18nReducer(initialI18nState, ev(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'en', default_namespace: 'platform' }));
        expect(next.locale).toBe('en');
        expect(next.defaultNamespace).toBe('platform');
    });

    it('I18N_LOCALE_FAILED фиксирует error', () => {
        const next = i18nReducer(initialI18nState, ev(CoreEvents.I18N_LOCALE_FAILED, { message: 'no bundle' }));
        expect(next.error).toBe('no bundle');
    });

    it('I18N_NAMESPACE_SET_REQUESTED обновляет defaultNamespace', () => {
        const next = i18nReducer(initialI18nState, ev(I18N_NAMESPACE_SET_REQUESTED, { namespace: 'networkle' }));
        expect(next.defaultNamespace).toBe('networkle');
    });

    it('тот же namespace → no-op', () => {
        const seeded = { ...initialI18nState, defaultNamespace: 'networkle' };
        expect(i18nReducer(seeded, ev(I18N_NAMESPACE_SET_REQUESTED, { namespace: 'networkle' }))).toBe(seeded);
    });
});

describe('локаль оболочки и Flow UI', () => {
    it('отличает выбор языка от одноимённого суффикса и пустого значения', () => {
        vi.stubGlobal('localStorage', { getItem: () => ' ' });
        try {
            expect(readStoredUiLocale({ cookie: 'app_language=en; language= ru-RU ' })).toBe('ru-RU');
            expect(readStoredUiLocale({ cookie: 'language= ' })).toBeUndefined();
        } finally {
            vi.unstubAllGlobals();
        }
    });

    it('хранилище опережает cookie, явный язык встроенного чата опережает хранилище', () => {
        vi.stubGlobal('localStorage', { getItem: () => ' RU-ru ' });
        try {
            expect(readStoredUiLocale({ cookie: 'language=en' })).toBe('RU-ru');
            expect(resolveFlowUILocale('auto')).toBe('ru');
            expect(resolveFlowUILocale('en')).toBe('en');
        } finally {
            vi.unstubAllGlobals();
        }
    });
});

describe('Public route language', () => {
    it('uses the Russian alternate even for an English browser, without changing private routes', () => {
        vi.stubGlobal('document', { head: { querySelector: () => ({ href: 'https://example.test/products/wiki' }) } });
        vi.stubGlobal('localStorage', { getItem: () => 'en' });
        try {
            vi.stubGlobal('location', { pathname: '/products/wiki' });
            expect(resolveInitialUiLocale()).toBe('ru');
            vi.stubGlobal('location', { pathname: '/en/products/wiki' });
            expect(resolveInitialUiLocale()).toBe('en');
            vi.stubGlobal('location', { pathname: '/dashboard' });
            expect(resolveInitialUiLocale()).toBe('en');
        } finally {
            vi.unstubAllGlobals();
        }
    });
});
