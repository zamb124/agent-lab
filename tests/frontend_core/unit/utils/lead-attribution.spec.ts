/**
 * lead-attribution: разбор входа, семантика захвата и payload заявки.
 */

import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { installFakeStorage } from '../../helpers/fake-storage.js';
import { platformStorageKey } from '@platform/lib/utils/storage-keys.js';
import {
    buildLeadAttributionPayload,
    captureLeadAttribution,
    parseAttributionInput,
    readStoredLeadAttribution,
    shouldCaptureAttribution,
    writeStoredLeadAttribution,
} from '../../../../apps/frontend/ui/_helpers/lead-attribution.js';

import { beginAnalytics, consentKey } from '../../../../apps/frontend/ui/_helpers/analytics-permission.js';

const STORAGE_KEY = platformStorageKey('frontend', 'lead_attribution');

let storage: ReturnType<typeof installFakeStorage>;

beforeEach(() => {
    storage = installFakeStorage();
    storage.localStorage.setItem(consentKey, JSON.stringify({
        analyticsOffered: true, analyticsAllowed: true, decision: 'accept_all',
        consentTextVersion: 'v1', cookieConsentId: 'consent-1',
    }));
    beginAnalytics('v1');
});

afterEach(() => {
    storage.uninstall();
});

const CAMPAIGN_INPUT = {
    search: '?utm_source=google&utm_medium=cpc&utm_campaign=launch&utm_term=agents&utm_content=banner',
    referer: 'https://google.com/search?q=agents',
    pathname: '/products/linnex',
};

describe('parseAttributionInput', () => {
    it('разбирает полный набор меток, referer и путь', () => {
        const parsed = parseAttributionInput(CAMPAIGN_INPUT);
        expect(parsed).toEqual({
            utm_source: 'google',
            utm_medium: 'cpc',
            utm_campaign: 'launch',
            utm_term: 'agents',
            utm_content: 'banner',
            referer_host: 'google.com',
            landing_path: '/products/linnex',
        });
    });

    it('пустой вход даёт null-поля без падения', () => {
        const parsed = parseAttributionInput({ search: '', referer: '', pathname: '/' });
        expect(parsed.utm_source).toBeNull();
        expect(parsed.referer_host).toBeNull();
        expect(parsed.landing_path).toBe('/');
    });

    it('ключи меток сравниваются в lowercase', () => {
        const parsed = parseAttributionInput({ search: '?UTM_SOURCE=vc&utm_Medium=post', referer: '', pathname: '/' });
        expect(parsed.utm_source).toBe('vc');
        expect(parsed.utm_medium).toBe('post');
    });

    it('пустые значения меток трактуются как отсутствующие', () => {
        const parsed = parseAttributionInput({ search: '?utm_source=&utm_medium=cpc', referer: '', pathname: '/' });
        expect(parsed.utm_source).toBeNull();
        expect(parsed.utm_medium).toBe('cpc');
    });

    it('усекает значения до лимитов backend-валидации', () => {
        const longValue = 'x'.repeat(500);
        const parsed = parseAttributionInput({
            search: `?utm_source=${longValue}`,
            referer: `https://${longValue}.example.com/`,
            pathname: `/${longValue}`,
        });
        expect(parsed.utm_source).toHaveLength(200);
        expect(parsed.referer_host).toHaveLength(200);
        expect(parsed.landing_path).toHaveLength(500);
    });

    it('битый referer даёт null-хост, а не исключение', () => {
        const parsed = parseAttributionInput({ search: '', referer: 'not a url', pathname: '/' });
        expect(parsed.referer_host).toBeNull();
    });

    it('host referer без порта', () => {
        const parsed = parseAttributionInput({ search: '', referer: 'https://t.me:443/channel', pathname: '/' });
        expect(parsed.referer_host).toBe('t.me');
    });

    it('отказывает нестроковым входам', () => {
        expect(() => parseAttributionInput({ search: null, referer: '', pathname: '/' })).toThrow('strings required');
        expect(() => parseAttributionInput({})).toThrow('strings required');
    });
});

describe('shouldCaptureAttribution', () => {
    const incomingPlain = parseAttributionInput({ search: '', referer: '', pathname: '/' });
    const incomingCampaign = parseAttributionInput(CAMPAIGN_INPUT);

    it('без сохранённого — писать всегда, даже визит без меток', () => {
        expect(shouldCaptureAttribution({ stored: null, incoming: incomingPlain })).toBe(true);
    });

    it('с сохранённым и визитом без меток — не трогать', () => {
        expect(shouldCaptureAttribution({ stored: incomingPlain, incoming: incomingPlain })).toBe(false);
    });

    it('сохранённое перезаписывается визитом с utm_source', () => {
        expect(shouldCaptureAttribution({ stored: incomingPlain, incoming: incomingCampaign })).toBe(true);
    });

    it('utm_medium без utm_source не перезаписывает', () => {
        const partial = parseAttributionInput({ search: '?utm_medium=cpc', referer: '', pathname: '/' });
        expect(shouldCaptureAttribution({ stored: incomingPlain, incoming: partial })).toBe(false);
    });
});

describe('captureLeadAttribution + storage', () => {
    it('не запоминает и не подставляет источник без отдельного согласия', () => {
        storage.localStorage.removeItem(consentKey);
        captureLeadAttribution(CAMPAIGN_INPUT);
        expect(storage.localStorage.getItem(STORAGE_KEY)).toBeNull();
        expect(buildLeadAttributionPayload()).toEqual({});
    });

    it('первый визит без меток фиксирует referer и landing', () => {
        captureLeadAttribution({ search: '', referer: 'https://ya.ru/', pathname: '/blog/hello' });
        const stored = readStoredLeadAttribution();
        expect(stored).not.toBeNull();
        expect(stored?.referer_host).toBe('ya.ru');
        expect(stored?.landing_path).toBe('/blog/hello');
        expect(stored?.utm_source).toBeNull();
    });

    it('навигация без меток не затирает первый вход', () => {
        captureLeadAttribution(CAMPAIGN_INPUT);
        captureLeadAttribution({ search: '', referer: '', pathname: '/blog/other' });
        const stored = readStoredLeadAttribution();
        expect(stored?.utm_source).toBe('google');
        expect(stored?.landing_path).toBe('/products/linnex');
    });

    it('возврат по новой кампании перезаписывает целиком', () => {
        captureLeadAttribution(CAMPAIGN_INPUT);
        captureLeadAttribution({
            search: '?utm_source=telegram&utm_medium=social',
            referer: 'https://t.me/channel',
            pathname: '/',
        });
        const stored = readStoredLeadAttribution();
        expect(stored?.utm_source).toBe('telegram');
        expect(stored?.utm_campaign).toBeNull();
        expect(stored?.referer_host).toBe('t.me');
        expect(stored?.landing_path).toBe('/');
    });

    it('ключ хранилища канонический platform:frontend:lead_attribution', () => {
        captureLeadAttribution(CAMPAIGN_INPUT);
        expect(storage.localStorage.getItem(STORAGE_KEY)).not.toBeNull();
        expect(STORAGE_KEY).toBe('platform:frontend:lead_attribution');
    });

    it('writeStoredLeadAttribution отказывает не-записи', () => {
        expect(() => writeStoredLeadAttribution(null as never)).toThrow('record required');
    });
});

describe('buildLeadAttributionPayload', () => {
    it('без захвата — пустой объект', () => {
        expect(buildLeadAttributionPayload()).toEqual({});
    });

    it('несёт только непустые поля', () => {
        captureLeadAttribution({
            search: '?utm_source=google&utm_medium=cpc',
            referer: 'https://google.com/',
            pathname: '/',
        });
        const payload = buildLeadAttributionPayload();
        expect(payload).toEqual({
            cookie_consent_id: 'consent-1',
            utm_source: 'google',
            utm_medium: 'cpc',
            referer_host: 'google.com',
            landing_path: '/',
        });
        expect('utm_campaign' in payload).toBe(false);
    });
});
