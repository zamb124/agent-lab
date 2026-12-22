/**
 * public-analytics: сниппеты счётчиков, инжект, SPA-хиты и цели конверсии.
 */

import { describe, it, expect, afterEach, vi } from 'vitest';
import {
    buildGoogleTagBootstrapText,
    buildGoogleTagScriptSrc,
    buildYandexMetrikaScriptText,
} from '../../../../apps/frontend/ui/_helpers/public-analytics.js';

type AnalyticsModule = typeof import('../../../../apps/frontend/ui/_helpers/public-analytics.js');

async function freshAnalytics(): Promise<AnalyticsModule> {
    vi.resetModules();
    return await import('../../../../apps/frontend/ui/_helpers/public-analytics.js');
}

function withWindow(ym?: unknown, dataLayer?: unknown) {
    const prev = globalThis.window;
    const fakeWindow: Record<string, unknown> = {};
    if (ym !== undefined) fakeWindow.ym = ym;
    if (dataLayer !== undefined) fakeWindow.dataLayer = dataLayer;
    Object.defineProperty(globalThis, 'window', { value: fakeWindow, configurable: true, writable: true });
    return () => {
        Object.defineProperty(globalThis, 'window', { value: prev, configurable: true, writable: true });
    };
}

interface FakeDocument {
    inserted: Array<Record<string, unknown>>;
    restore: () => void;
}

function withDocument(): FakeDocument {
    const prev = globalThis.document;
    const inserted: Array<Record<string, unknown>> = [];
    const fakeDocument = {
        head: {
            appendChild(el: Record<string, unknown>) {
                inserted.push(el);
                return el;
            },
        },
        createElement(tag: string) {
            return { tag, async: false, src: '', textContent: '' };
        },
    };
    Object.defineProperty(globalThis, 'document', { value: fakeDocument, configurable: true, writable: true });
    return {
        inserted,
        restore: () => {
            Object.defineProperty(globalThis, 'document', { value: prev, configurable: true, writable: true });
        },
    };
}

function injectBoth(analytics: AnalyticsModule) {
    analytics.injectPublicAnalytics({
        yandexMetrikaId: '115021887',
        googleTagManagerContainerId: 'GTM-N72T6VSR',
        initialUrl: 'https://linnex.io/',
    });
}

describe('buildYandexMetrikaScriptText', () => {
    it('содержит id в URL tag.js и числовой id в init', () => {
        const text = buildYandexMetrikaScriptText('115021887');
        expect(text).toContain('https://mc.yandex.ru/metrika/tag.js?id=115021887');
        expect(text).toContain('ym(115021887, "init"');
    });

    it('несёт точные параметры инициализации счётчика владельца', () => {
        const text = buildYandexMetrikaScriptText('115021887');
        expect(text).toContain('ssr:true');
        expect(text).toContain('webvisor:true');
        expect(text).toContain('clickmap:true');
        expect(text).toContain('ecommerce:"dataLayer"');
        expect(text).toContain('referrer:document.referrer');
        expect(text).toContain('url:location.href');
        expect(text).toContain('accurateTrackBounce:true');
        expect(text).toContain('trackLinks:true');
    });

    it('отказывает нечисловому и пустому id', () => {
        expect(() => buildYandexMetrikaScriptText('abc')).toThrow('numeric counterId');
        expect(() => buildYandexMetrikaScriptText('')).toThrow('numeric counterId');
    });
});

describe('buildGoogleTagScriptSrc / buildGoogleTagBootstrapText', () => {
    it('src — gtm.js с id контейнера', () => {
        expect(buildGoogleTagScriptSrc('GTM-N72T6VSR')).toBe('https://www.googletagmanager.com/gtm.js?id=GTM-N72T6VSR');
    });

    it('отказывает id не-контейнера', () => {
        expect(() => buildGoogleTagScriptSrc('G-F20GB1FSVG')).toThrow('GTM-');
    });

    it('bootstrap — очередь dataLayer и стартовый gtag js без config', () => {
        const text = buildGoogleTagBootstrapText();
        expect(text).toContain('window.dataLayer = window.dataLayer || [];');
        expect(text).toContain('gtag("js", new Date());');
        expect(text).not.toContain('config');
    });
});

describe('injectPublicAnalytics', () => {
    let restoreDocument: () => void = () => undefined;

    afterEach(() => {
        restoreDocument();
        restoreDocument = () => undefined;
    });

    it('вставляет bootstrap перед gtm.js и inline-сниппет Метрики', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        injectBoth(analytics);
        expect(doc.inserted).toHaveLength(3);
        const [bootstrap, tag, metrika] = doc.inserted;
        expect(bootstrap?.textContent).toContain('window.dataLayer');
        expect(tag?.src).toBe('https://www.googletagmanager.com/gtm.js?id=GTM-N72T6VSR');
        expect(tag?.async).toBe(true);
        expect(metrika?.textContent).toContain('ym(115021887, "init"');
    });

    it('повторный инжект — no-op, дубля скриптов нет', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        injectBoth(analytics);
        injectBoth(analytics);
        expect(doc.inserted).toHaveLength(3);
        expect(analytics.publicAnalyticsInjected()).toBe(true);
    });

    it('до инжекта predicate false', async () => {
        const analytics = await freshAnalytics();
        expect(analytics.publicAnalyticsInjected()).toBe(false);
    });

    it('только Метрика без GTM — один скрипт', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        analytics.injectPublicAnalytics({
            yandexMetrikaId: '115021887',
            googleTagManagerContainerId: null,
            initialUrl: 'https://linnex.io/',
        });
        expect(doc.inserted).toHaveLength(1);
        expect(doc.inserted[0]?.textContent).toContain('ym(115021887, "init"');
    });

    it('битый id Метрики падает до любой вставки — частичного инжекта нет', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        expect(() => analytics.injectPublicAnalytics({
            yandexMetrikaId: 'abc',
            googleTagManagerContainerId: 'GTM-N72T6VSR',
            initialUrl: 'https://linnex.io/',
        })).toThrow('numeric counterId');
        expect(doc.inserted).toHaveLength(0);
    });

    it('оба id пустые — конфигурационная аномалия, падение', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        expect(() => analytics.injectPublicAnalytics({
            yandexMetrikaId: null,
            googleTagManagerContainerId: '',
            initialUrl: 'https://linnex.io/',
        })).toThrow('counter id required');
    });

    it('требует initialUrl', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        expect(() => analytics.injectPublicAnalytics({
            yandexMetrikaId: '115021887',
            googleTagManagerContainerId: null,
            initialUrl: '',
        })).toThrow('initialUrl');
    });
});

describe('trackPublicHit', () => {
    let restore: () => void = () => undefined;
    let restoreDocument: () => void = () => undefined;

    afterEach(() => {
        restore();
        restore = () => undefined;
        restoreDocument();
        restoreDocument = () => undefined;
    });

    function injectWithDocument(analytics: AnalyticsModule, params: Record<string, unknown> = {}) {
        const doc = withDocument();
        restoreDocument = doc.restore;
        analytics.injectPublicAnalytics({
            yandexMetrikaId: '115021887',
            googleTagManagerContainerId: 'GTM-N72T6VSR',
            initialUrl: 'https://linnex.io/',
            ...params,
        });
    }

    it('до инжекта — no-op без window.ym', async () => {
        const analytics = await freshAnalytics();
        restore = withWindow();
        expect(() => analytics.trackPublicHit('https://linnex.io/products/networkle')).not.toThrow();
    });

    it('первый переход после инжекта стреляет ym hit с полным URL', async () => {
        const analytics = await freshAnalytics();
        const calls: unknown[][] = [];
        restore = withWindow((...args: unknown[]) => calls.push(args));
        injectWithDocument(analytics);
        analytics.trackPublicHit('https://linnex.io/products/networkle');
        expect(calls).toEqual([[115021887, 'hit', 'https://linnex.io/products/networkle']]);
    });

    it('дедуплицирует повторный hit того же URL', async () => {
        const analytics = await freshAnalytics();
        const calls: unknown[][] = [];
        restore = withWindow((...args: unknown[]) => calls.push(args));
        injectWithDocument(analytics);
        analytics.trackPublicHit('https://linnex.io/products/networkle');
        analytics.trackPublicHit('https://linnex.io/products/networkle');
        expect(calls).toHaveLength(1);
    });

    it('URL инжекта не хитуется повторно: первый хит отдал ym init', async () => {
        const analytics = await freshAnalytics();
        const calls: unknown[][] = [];
        restore = withWindow((...args: unknown[]) => calls.push(args));
        injectWithDocument(analytics);
        analytics.trackPublicHit('https://linnex.io/');
        expect(calls).toHaveLength(0);
    });

    it('без счётчика Метрики хиты не уходят', async () => {
        const analytics = await freshAnalytics();
        const calls: unknown[][] = [];
        restore = withWindow((...args: unknown[]) => calls.push(args));
        injectWithDocument(analytics, { yandexMetrikaId: null });
        analytics.trackPublicHit('https://linnex.io/products/networkle');
        expect(calls).toHaveLength(0);
    });

    it('падает если инжект был, а window.ym нет — аномалия, не тишина', async () => {
        const analytics = await freshAnalytics();
        restore = withWindow();
        injectWithDocument(analytics);
        expect(() => analytics.trackPublicHit('https://linnex.io/products/networkle')).toThrow('window.ym');
    });
});

describe('trackPublicGoal', () => {
    let restore: () => void = () => undefined;
    let restoreDocument: () => void = () => undefined;

    afterEach(() => {
        restore();
        restore = () => undefined;
        restoreDocument();
        restoreDocument = () => undefined;
    });

    function injectWithDocument(analytics: AnalyticsModule, params: Record<string, unknown> = {}) {
        const doc = withDocument();
        restoreDocument = doc.restore;
        analytics.injectPublicAnalytics({
            yandexMetrikaId: '115021887',
            googleTagManagerContainerId: 'GTM-N72T6VSR',
            initialUrl: 'https://linnex.io/',
            ...params,
        });
    }

    it('до инжекта — no-op: без согласия трекинга нет', async () => {
        const analytics = await freshAnalytics();
        const dataLayer: unknown[] = [];
        restore = withWindow(undefined, dataLayer);
        expect(() => analytics.trackPublicGoal('lead_submit')).not.toThrow();
        expect(dataLayer).toHaveLength(0);
    });

    it('шлёт reachGoal в Метрику и event в dataLayer', async () => {
        const analytics = await freshAnalytics();
        const calls: unknown[][] = [];
        const dataLayer: unknown[] = [];
        restore = withWindow((...args: unknown[]) => calls.push(args), dataLayer);
        injectWithDocument(analytics);
        analytics.trackPublicGoal('lead_submit');
        expect(calls).toEqual([[115021887, 'reachGoal', 'lead_submit']]);
        expect(dataLayer).toEqual([{ event: 'lead_submit' }]);
    });

    it('без GTM в dataLayer не пишет', async () => {
        const analytics = await freshAnalytics();
        const calls: unknown[][] = [];
        const dataLayer: unknown[] = [];
        restore = withWindow((...args: unknown[]) => calls.push(args), dataLayer);
        injectWithDocument(analytics, { googleTagManagerContainerId: null });
        analytics.trackPublicGoal('demo_start');
        expect(calls).toEqual([[115021887, 'reachGoal', 'demo_start']]);
        expect(dataLayer).toHaveLength(0);
    });

    it('без Метрики пишет только dataLayer', async () => {
        const analytics = await freshAnalytics();
        const dataLayer: unknown[] = [];
        restore = withWindow(undefined, dataLayer);
        injectWithDocument(analytics, { yandexMetrikaId: null });
        analytics.trackPublicGoal('demo_start');
        expect(dataLayer).toEqual([{ event: 'demo_start' }]);
    });

    it('отказывает пустой цели', async () => {
        const analytics = await freshAnalytics();
        restore = withWindow();
        expect(() => analytics.trackPublicGoal('')).toThrow('goal required');
    });
});
