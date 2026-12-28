/**
 * public-analytics: сниппеты счётчиков, инжект, SPA-хиты и цели конверсии.
 */

import { describe, it, expect, afterEach, vi } from 'vitest';
import {
    buildYandexMetrikaScriptText,
} from '../../../../apps/frontend/ui/_helpers/public-analytics.js';

type AnalyticsModule = typeof import('../../../../apps/frontend/ui/_helpers/public-analytics.js');

async function freshAnalytics(): Promise<AnalyticsModule> {
    vi.resetModules();
    return await import('../../../../apps/frontend/ui/_helpers/public-analytics.js');
}

function withWindow(ym?: unknown) {
    const prev = globalThis.window;
    const fakeWindow: Record<string, unknown> = {};
    if (ym !== undefined) fakeWindow.ym = ym;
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

function injectMetrika(analytics: AnalyticsModule) {
    analytics.injectPublicAnalytics({
        yandexMetrikaId: '115021887',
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

describe('injectPublicAnalytics', () => {
    let restoreDocument: () => void = () => undefined;

    afterEach(() => {
        restoreDocument();
        restoreDocument = () => undefined;
    });

    it('вставляет только один скрипт с единственным адресом Метрики', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        injectMetrika(analytics);
        expect(doc.inserted).toHaveLength(1);
        const [script] = doc.inserted;
        expect(script?.src).toBe('');
        expect(String(script?.textContent).match(/https?:[^"]+/g)).toEqual([
            'https://mc.yandex.ru/metrika/tag.js?id=115021887',
        ]);
    });

    it('повторный инжект — no-op, дубля скриптов нет', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        injectMetrika(analytics);
        injectMetrika(analytics);
        expect(doc.inserted).toHaveLength(1);
        expect(analytics.publicAnalyticsInjected()).toBe(true);
    });

    it('до инжекта predicate false', async () => {
        const analytics = await freshAnalytics();
        expect(analytics.publicAnalyticsInjected()).toBe(false);
    });

    it('битый id Метрики падает до любой вставки — частичного инжекта нет', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        expect(() => analytics.injectPublicAnalytics({
            yandexMetrikaId: 'abc',
            initialUrl: 'https://linnex.io/',
        })).toThrow('numeric counterId');
        expect(doc.inserted).toHaveLength(0);
    });

    it('id отсутствует — конфигурационная аномалия, падение', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        expect(() => analytics.injectPublicAnalytics({
            yandexMetrikaId: null,
            initialUrl: 'https://linnex.io/',
        })).toThrow('counter id required');
    });

    it('требует initialUrl', async () => {
        const analytics = await freshAnalytics();
        const doc = withDocument();
        restoreDocument = doc.restore;
        expect(() => analytics.injectPublicAnalytics({
            yandexMetrikaId: '115021887',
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

    function injectWithDocument(analytics: AnalyticsModule) {
        restoreDocument = withDocument().restore;
        injectMetrika(analytics);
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

    function injectWithDocument(analytics: AnalyticsModule) {
        restoreDocument = withDocument().restore;
        injectMetrika(analytics);
    }

    it('без согласия цели не отправляются', async () => {
        const analytics = await freshAnalytics();
        const calls: unknown[][] = [];
        restore = withWindow((...args: unknown[]) => calls.push(args));
        analytics.trackPublicGoal('lead_submit');
        expect(calls).toEqual([]);
    });

    it('отправляет цели только через reachGoal', async () => {
        const analytics = await freshAnalytics();
        const calls: unknown[][] = [];
        restore = withWindow((...args: unknown[]) => calls.push(args));
        injectWithDocument(analytics);
        analytics.trackPublicGoal('lead_submit');
        analytics.trackPublicGoal('demo_start');
        expect(calls).toEqual([[115021887, 'reachGoal', 'lead_submit'], [115021887, 'reachGoal', 'demo_start']]);
    });

    it('отказывает пустой цели', async () => {
        const analytics = await freshAnalytics();
        restore = withWindow();
        expect(() => analytics.trackPublicGoal('')).toThrow('goal required');
    });
});
