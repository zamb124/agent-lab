import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { createI18nEffect, isI18nBundleReady, translate } from '@platform/lib/events/effects/i18n.effect.js';
import { CoreEvents } from '@platform/lib/events/contract.js';
import { installFakeStorage } from '../../helpers/fake-storage.js';
import { installFetchMock } from '../../helpers/mock-fetch.js';
import { installDomShim } from '../../helpers/dom-shim.js';
import { buildCtx } from '../../helpers/bus-fixtures.js';

let dom: ReturnType<typeof installDomShim>;
let storage: ReturnType<typeof installFakeStorage>;
let fetchMock: ReturnType<typeof installFetchMock>;

beforeEach(() => {
    dom = installDomShim();
    storage = installFakeStorage();
    fetchMock = installFetchMock();
    // document.cookie shim
    if (!dom) throw new Error('dom required');

    dom.document.cookie = '';
});
afterEach(() => {
    fetchMock.uninstall();
    storage.uninstall();
    dom.uninstall();
});

import { testEvent as ev } from '../../helpers/bus-fixtures.js';
import { prop } from '../../helpers/prop.js';
import type { DispatchedRecord } from '../../helpers/bus-fixtures.js';

describe('createI18nEffect: bootstrap', () => {
    it('эмитит I18N_LOCALE_REQUESTED с stored locale', async () => {
        storage.localStorage.setItem('platform:core:locale', 'en');
        const dispatched: DispatchedRecord[] = [];
        await createI18nEffect({ baseUrl: '/svc' })(ev(CoreEvents.APP_BOOTSTRAP_STARTED), buildCtx(() => ({}), dispatched));
        const req = dispatched.find((d) => d.type === CoreEvents.I18N_LOCALE_REQUESTED);
        expect(prop(req?.payload, 'locale')).toBe('en');
    });

    it('без сохранённого locale — en из navigator.language', async () => {
        Object.defineProperty(globalThis.navigator, 'language', { value: 'en-US', configurable: true });
        const dispatched: DispatchedRecord[] = [];
        await createI18nEffect({ baseUrl: '/svc' })(ev(CoreEvents.APP_BOOTSTRAP_STARTED), buildCtx(() => ({}), dispatched));
        const req = dispatched.find((d) => d.type === CoreEvents.I18N_LOCALE_REQUESTED);
        expect(prop(req?.payload, 'locale')).toBe('en');
    });

    it('без сохранённого locale — не-en язык браузера даёт ru', async () => {
        Object.defineProperty(globalThis.navigator, 'language', { value: 'fr-FR', configurable: true });
        const dispatched: DispatchedRecord[] = [];
        await createI18nEffect({ baseUrl: '/svc' })(ev(CoreEvents.APP_BOOTSTRAP_STARTED), buildCtx(() => ({}), dispatched));
        const req = dispatched.find((d) => d.type === CoreEvents.I18N_LOCALE_REQUESTED);
        expect(prop(req?.payload, 'locale')).toBe('ru');
    });
});

describe('createI18nEffect: LOCALE_REQUESTED', () => {
    it('требует locale', async () => {
        await expect(createI18nEffect({ baseUrl: '/svc' })(ev(CoreEvents.I18N_LOCALE_REQUESTED, {}), buildCtx(() => ({}), []))).rejects.toThrow(/locale/);
    });

    it('успех → LOADED + CHANGED + persists в localStorage', async () => {
        fetchMock.respondJson('GET', '/api/i18n/en', { hello: 'Hello' });
        const dispatched: DispatchedRecord[] = [];
        await createI18nEffect({ baseUrl: '/svc' })(ev(CoreEvents.I18N_LOCALE_REQUESTED, { locale: 'en' }), buildCtx(() => ({}), dispatched));
        const types = dispatched.map((d) => d.type);
        expect(types).toContain(CoreEvents.I18N_LOCALE_LOADED);
        expect(types).toContain(CoreEvents.I18N_LOCALE_CHANGED);
        expect(storage.localStorage.getItem('platform:core:locale')).toBe('en');
    });

    it('догрузка переводов защищена от запоздавшего ответа при запуске', async () => {
        fetchMock.respondJson('GET', '/api/i18n/ru', { title: 'Старый' });
        const dispatched: DispatchedRecord[] = [];
        const ctx = buildCtx(() => ({}), dispatched);
        const effect = createI18nEffect();
        const initial = effect(ev(CoreEvents.I18N_LOCALE_REQUESTED, { locale: 'ru' }), ctx);
        await effect(ev(CoreEvents.I18N_LOCALE_LOADED, { locale: 'ru', bundle: { title: 'Новый' } }), ctx);
        await initial;
        expect(dispatched).toEqual([]);
        expect(storage.localStorage.getItem('platform:core:locale')).toBeNull();
        expect(dom.document.cookie).toBe('');
    });

    it('поздний отказ не отменяет следующий выбор языка', async () => {
        fetchMock.respondStatus('GET', '/api/i18n/ru', 500);
        fetchMock.respondJson('GET', '/api/i18n/en', { title: 'New' });
        const dispatched: DispatchedRecord[] = [];
        const ctx = buildCtx(() => ({}), dispatched);
        const effect = createI18nEffect();
        await Promise.all(['ru', 'en'].map(locale => effect(ev(CoreEvents.I18N_LOCALE_REQUESTED, { locale }), ctx)));
        expect(dispatched.map(row => row.type)).toEqual([CoreEvents.I18N_LOCALE_LOADED, CoreEvents.I18N_LOCALE_CHANGED]);
        expect(storage.localStorage.getItem('platform:core:locale')).toBe('en');
    });

    it('ошибка → LOCALE_FAILED', async () => {
        fetchMock.respondStatus('GET', '/api/i18n/en', 500);
        const dispatched: DispatchedRecord[] = [];
        await createI18nEffect({ baseUrl: '/svc' })(ev(CoreEvents.I18N_LOCALE_REQUESTED, { locale: 'en' }), buildCtx(() => ({}), dispatched));
        expect(dispatched.find((d) => d.type === CoreEvents.I18N_LOCALE_FAILED)).toBeTruthy();
    });
});

describe('translate', () => {
    const bundle = {
        ru: {
            common: { hello: 'Привет' },
            networkle: { title: 'NETWORKLE' },
            with_var: 'Привет, {{name}}',
            single_brace: 'Old {name}',
            section_3: {
                title: 'Секция',
                list: ['Первый пункт', 'Пункт про {name}'],
            },
        },
    };
    const stateWith = (defaultNamespace: string | null) => ({
        translations: bundle,
        locale: 'ru',
        defaultNamespace,
    });

    it('пустой key → ""', () => {
        expect(translate(stateWith(null), '')).toBe('');
    });

    it('нет bundle для locale — возвращает key', () => {
        expect(translate({ translations: {}, locale: 'ru', defaultNamespace: null }, 'common.hello')).toBe('common.hello');
    });

    it('прямой путь', () => {
        expect(translate(stateWith(null), 'common.hello')).toBe('Привет');
    });

    it('явный namespace', () => {
        expect(translate(stateWith(null), 'title', null, 'networkle')).toBe('NETWORKLE');
    });

    it('default namespace', () => {
        expect(translate(stateWith('networkle'), 'title')).toBe('NETWORKLE');
    });

    it('подстановка {{var}}', () => {
        expect(translate(stateWith(null), 'with_var', { name: 'Alice' })).toBe('Привет, Alice');
    });

    it('подстановка {var} (single)', () => {
        expect(translate(stateWith(null), 'single_brace', { name: 'Bob' })).toBe('Old Bob');
    });

    it('элемент списка по числовому индексу', () => {
        expect(translate(stateWith(null), 'section_3.list.0')).toBe('Первый пункт');
    });

    it('элемент списка с подстановкой {var}', () => {
        expect(translate(stateWith(null), 'section_3.list.1', { name: 'Bob' })).toBe('Пункт про Bob');
    });

    it('индекс за границей списка → возвращает key', () => {
        expect(translate(stateWith(null), 'section_3.list.5')).toBe('section_3.list.5');
    });

    it('не найдено → возвращает key', () => {
        expect(translate(stateWith(null), 'missing.key')).toBe('missing.key');
    });
});

describe('isI18nBundleReady', () => {
    it('bootstrap stub только с common — не готов', () => {
        expect(isI18nBundleReady({
            loading: false,
            locale: 'ru',
            translations: { ru: { common: { loading: 'Загрузка...' } } },
        })).toBe(false);
    });

    it('loading — не готов', () => {
        expect(isI18nBundleReady({
            loading: true,
            locale: 'ru',
            translations: { ru: { billing: { toast_payment_fail: 'Оплата не прошла' } } },
        })).toBe(false);
    });

    it('полный бандл с billing — готов', () => {
        expect(isI18nBundleReady({
            loading: false,
            locale: 'ru',
            translations: {
                ru: {
                    common: { loading: 'Загрузка...' },
                    billing: { toast_payment_fail: 'Оплата не прошла. Средства не зачислены.' },
                },
            },
        })).toBe(true);
    });
});
