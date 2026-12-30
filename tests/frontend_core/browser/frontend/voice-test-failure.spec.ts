/**
 * Проверка произношения: ожидание, отказ с причиной и подтверждённый результат.
 */

import { speechConnection, speechProfiles } from '../../helpers/speech-profiles.js';
import { voiceSettingsFetch } from './voice-settings-fixture.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { prices } from '../helpers/company-prices.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import { companyVoiceProvidersCatalogLoadOp } from '@platform/lib/events/resources/voice-providers-catalog.resource.js';
import {
    companyVoiceProvidersLoadOp,
    companyVoiceProvidersUpsertOp,
    companyVoiceProvidersRemoveOp,
} from '@platform/lib/events/resources/voice-company-providers.resource.js';
import {
    companyPronunciationRulesLoadOp,
    companyPronunciationRuleCreateOp,
    companyPronunciationRuleUpdateOp,
    companyPronunciationRuleDeleteOp,
    companyPronunciationRuleTestOp,
} from '@platform/lib/events/resources/voice-company-pronunciation-rules.resource.js';
import '../../../../apps/frontend/ui/pages/company-voice-providers/company-voice-providers-page.js';

const SHOT_PENDING = '/tmp/voice-test-pending.png';
const SHOT_FAILED = '/tmp/voice-test-failed.png';
const SHOT_OK = '/tmp/voice-test-ok.png';
const SHOT_BAD = '/tmp/voice-test-bad-body.png';
const SHOT_FLAG = '/tmp/voice-test-missing-changed.png';

type VoicePage = HTMLElement & {
    _testText: string;
    _testResult: { original: string; transformed: string; changed: boolean } | null;
    requestUpdate: () => Promise<unknown>;
};

type TestMode = 'slow-fail' | 'fail' | 'ok' | 'bad-body' | 'missing-changed';

const realFetch = window.fetch;
let testMode: TestMode = 'fail';
let testCalls = 0;
let badBody: unknown = {};

const realRequest = platformWs.request;

function seedCompany() {
    getPlatformBus().dispatch(
        CoreEvents.AUTH_LOGIN_SUCCEEDED,
        { user: { user_id: 'u-1', company_id: 'co_1', name: 'Анна Соколова' } },
        { source: 'local' },
    );
}

function stubFetch() {
    const settings = voiceSettingsFetch(realFetch);
    window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
        if (url.includes('/pronunciation-rules/test')) {
            testCalls += 1;
            if (testMode === 'slow-fail') {
                await new Promise((resolve) => { setTimeout(resolve, 800); });
            }
            if (testMode === 'ok' || testMode === 'missing-changed') {
                const body = testMode === 'ok'
                    ? { original: 'Хуманитик', transformed: 'Хьюманитик', changed: true }
                    : { original: 'Хуманитик', transformed: 'Хуманитик' };
                return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
            }
            if (testMode === 'bad-body') {
                return new Response(JSON.stringify(badBody), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                });
            }
            return new Response(JSON.stringify({ detail: 'rules engine down' }), {
                status: 503,
                headers: { 'Content-Type': 'application/json' },
            });
        }
        return settings(input, init);
    };
}

function page(): VoicePage {
    const el = document.querySelector('frontend-company-voice-providers-page');
    if (!(el instanceof HTMLElement) || el.shadowRoot === null) {
        throw new Error('voice providers page required');
    }
    return el as VoicePage;
}

function testCard(): HTMLElement {
    const card = [...page().shadowRoot!.querySelectorAll('.pron-card')]
        .find((el) => el.textContent?.includes('Test rules'));
    if (!(card instanceof HTMLElement)) throw new Error('pronunciation test card required');
    return card;
}

function testButton(): HTMLElement {
    const button = [...testCard().querySelectorAll('glass-button')]
        .find((el) => el.textContent?.includes('Test'));
    if (!(button instanceof HTMLElement)) throw new Error('test button required');
    return button;
}

async function shoot(path: string) {
    const card = testCard();
    const top = card.getBoundingClientRect().top;
    if (top < 8 || top > 48) {
        window.scrollTo(0, window.scrollY + top - 16);
        await elementUpdated(page());
    }
    const box = card.getBoundingClientRect();
    const height = Math.min(box.height, window.innerHeight - box.top - 8);
    if (box.width < 200 || height < 80 || box.top < 0) {
        throw new Error(`voice test clip ${box.width}x${height} at ${box.top}`);
    }
    await executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height,
    });
}

describe('company voice settings', function () {
    this.timeout(30_000);

    beforeEach(async () => {
        await bootstrapLocalizedTestBus('frontend', {
            factories: [
                companyVoiceProvidersCatalogLoadOp,
                companyVoiceProvidersLoadOp,
                companyVoiceProvidersUpsertOp,
                companyVoiceProvidersRemoveOp,
                companyPronunciationRulesLoadOp,
                companyPronunciationRuleCreateOp,
                companyPronunciationRuleUpdateOp,
                companyPronunciationRuleDeleteOp,
                companyPronunciationRuleTestOp,
            ],
        }, 'en');
        const result = prices('co_1', '0');
        result.user_id = 'u-1';
        result.provider_options.inference?.push({key: 'tts', state: 'free', amount: '0', example_quantity: 1000, example_total: '0'});
        result.provider_options.cloud_ru?.push({key: 'tts', state: 'paid', amount: '0.002', example_quantity: 1000, example_total: '2'});
        platformWs.request = async request => request.type === 'frontend/billing/quotes_requested' ? result : realRequest.call(platformWs, request);
        seedCompany();
        testMode = 'slow-fail';
        testCalls = 0;
        stubFetch();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 980 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        window.fetch = realFetch;
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('при смене модели очищает голос и не переносит ключ и формат на другого провайдера', async () => {
        const writes: unknown[] = [];
        const fallback = window.fetch;
        window.fetch = async (input, init) => {
            const url = input instanceof Request ? input.url : String(input);
            const tts = {
                kind: 'tts' as const, provider: 'cloud_ru', model: 'openai/tts-1',
                response_format: 'mp3', voice: 'alloy', secrets_meta: { api_key_set: true },
            };
            if (url.endsWith('/voice-providers')) {
                return Response.json(speechProfiles('co_1', [tts], [speechConnection()]));
            }
            if (url.endsWith('/voice-providers/tts') && init?.method === 'PUT') {
                if (typeof init.body !== 'string') throw new Error('Expected JSON update');
                writes.push(JSON.parse(init.body));
                return Response.json(tts);
            }
            return fallback(input, init);
        };
        await fixture<TestEl>(html`<frontend-company-voice-providers-page></frontend-company-voice-providers-page>`);
        const card = () => page().shadowRoot!.querySelectorAll('.card')[1];
        const fields = () => card()?.querySelectorAll('platform-field');
        const change = async (index: number, value: string) => {
            const field = fields()?.[index];
            if (!field) throw new Error(`TTS field ${index} missing`);
            field.dispatchEvent(new CustomEvent('change', { detail: { value } }));
            await elementUpdated(page());
        };
        const save = () => {
            const button = card()?.querySelector<HTMLElement>('glass-button[variant="primary"]');
            if (!button) throw new Error('TTS save button missing');
            button.click();
        };
        await waitUntil(() => fields()?.length === 7, 'Cloud.ru credentials');
        const payment = () => card()?.querySelector('platform-price-chip')?.shadowRoot?.querySelector('button')?.dataset.mode;
        await waitUntil(() => payment() && payment() !== 'loading', 'Saved key');
        expect(payment()).to.equal('external');
        await change(1, 'openai/tts-1-hd');
        save();
        await waitUntil(() => writes.length === 1 && fields()?.length === 7, 'Model saved');
        expect(writes[0]).to.include({ provider: 'cloud_ru', model: 'openai/tts-1-hd', voice: null });
        expect(writes[0]).not.to.have.property('secrets');
        await change(6, 'test-only');
        await change(0, 'inference');
        expect(fields()?.length).to.equal(6);
        await waitUntil(() => payment() === 'free', 'New provider must not reuse the saved key');
        await change(1, 'local-tts');
        save();
        await waitUntil(() => writes.length === 2, 'Local selection saved');
        expect(writes[1]).to.include({
            provider: 'inference', model: 'local-tts', response_format: null, voice: null,
        });
        expect(writes[1]).not.to.have.property('secrets');
        await waitUntil(() => fields()?.length === 7, 'Page reload after save');
        const selector = fields()?.[0] as HTMLElement & { config: { values: {value: string; label: string; badge?: {label: string}}[] } };
        const options = selector.config.values;
        expect(options.find(option => option.value === 'custom:lab')).to.include({ label: 'Lab' });
        expect(options.find(option => option.value === 'custom:lab')?.badge?.label).to.equal('Own key');
        expect(options.find(option => option.value === 'inference')?.badge?.label).to.equal('Free');
        await change(0, 'custom:lab');
        await waitUntil(() => payment() === 'external', 'External connection');
        expect(fields()?.length).to.equal(6);
        expect(fields()?.[1]).to.have.property('placeholder', 'voice-a');
        expect(fields()?.[2]).to.have.property('type', 'string');
        await change(1, 'voice-b');
        await change(2, 'alice');
        expect(card()?.querySelector('[role="alert"]')).to.equal(null);
        save();
        await waitUntil(() => writes.length === 3, 'Company connection saved');
        expect(writes[2]).to.include({ provider: 'custom:lab', model: 'voice-b', voice: 'alice' });
        expect(writes[2]).not.to.have.property('secrets');
    });

    it('отказ оставляет причину, успех возвращает результат', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="width:760px;">
                <frontend-company-voice-providers-page></frontend-company-voice-providers-page>
            </div>
        `);
        await elementUpdated(page());
        await waitUntil(
            () => (page().shadowRoot?.textContent ?? '').includes('Pronunciation'),
            'voice tabs ready',
            { timeout: 4000 },
        );
        const tab = [...page().shadowRoot!.querySelectorAll('button')].find((el) => el.textContent?.includes('Pronunciation'));
        if (!(tab instanceof HTMLButtonElement)) throw new Error('pronunciation tab required');
        tab.click();
        await elementUpdated(page());
        await waitUntil(() => testCard().textContent?.includes('Test rules') === true, 'test card ready', { timeout: 4000 });

        expect(testButton().hasAttribute('disabled')).to.equal(true);
        page()._testText = '';
        await page().requestUpdate();
        await elementUpdated(page());
        testButton().click();
        expect(testCalls).to.equal(0);

        page()._testResult = { original: 'старое', transformed: 'старое', changed: false };
        page()._testText = 'Хуманитик';
        await page().requestUpdate();
        await elementUpdated(page());
        expect(page().shadowRoot?.querySelector('.test-result')).to.not.equal(null);

        testButton().click();
        await waitUntil(
            () => testCard().querySelector('platform-spinner') instanceof HTMLElement
                && page().shadowRoot?.querySelector('.test-result') === null,
            'test pending',
            { timeout: 4000 },
        );
        expect(page().shadowRoot?.querySelector('.test-error')).to.equal(null);
        await shoot(SHOT_PENDING);

        await waitUntil(
            () => (testCard().textContent ?? '').includes('Failed: rules engine down'),
            'test failed',
            { timeout: 4000 },
        );
        expect(page().shadowRoot?.querySelector('.test-result')).to.equal(null);
        const error = page().shadowRoot?.querySelector('.test-error');
        if (!(error instanceof HTMLElement)) throw new Error('test error required');
        expect(error.getAttribute('role')).to.equal('alert');
        expect(getComputedStyle(error).color).to.not.equal('');
        await shoot(SHOT_FAILED);

        testMode = 'ok';
        testButton().click();
        await waitUntil(
            () => (page().shadowRoot?.textContent ?? '').includes('Хьюманитик')
                && page().shadowRoot?.querySelector('.test-error') === null,
            'test succeeded',
            { timeout: 4000 },
        );
        const card = page().shadowRoot?.querySelector('.test-result');
        if (!(card instanceof HTMLElement)) throw new Error('confirmed result required');
        expect(card.classList.contains('result-changed')).to.equal(true);
        expect(card.textContent).to.contain('Хуманитик');
        await shoot(SHOT_OK);
        expect(testCalls).to.equal(2);
        void stage;
    });

    it('кривое тело 200 остаётся ошибкой, отсутствие changed — не смена', async () => {
        testMode = 'bad-body';
        badBody = { original: 12, transformed: null };
        await fixture<TestEl>(html`
            <div style="width:760px;">
                <frontend-company-voice-providers-page></frontend-company-voice-providers-page>
            </div>
        `);
        await elementUpdated(page());
        await waitUntil(
            () => (page().shadowRoot?.textContent ?? '').includes('Pronunciation'),
            'voice tabs ready',
            { timeout: 4000 },
        );
        const tab = [...page().shadowRoot!.querySelectorAll('button')].find((el) => el.textContent?.includes('Pronunciation'));
        if (!(tab instanceof HTMLButtonElement)) throw new Error('pronunciation tab required');
        tab.click();
        await elementUpdated(page());
        await waitUntil(() => testCard().textContent?.includes('Test rules') === true, 'test card ready', { timeout: 4000 });

        page()._testResult = { original: 'старое', transformed: 'старое', changed: false };
        page()._testText = 'Хуманитик';
        await page().requestUpdate();
        await elementUpdated(page());

        const expectBadBody = async () => {
            testButton().click();
            await waitUntil(
                () => (testCard().textContent ?? '').includes('original and transformed required'),
                'bad body failed',
                { timeout: 4000 },
            );
            expect(page().shadowRoot?.querySelector('.test-result')).to.equal(null);
        };
        await expectBadBody();
        await shoot(SHOT_BAD);

        badBody = {};
        await expectBadBody();
        badBody = ['Хуманитик'];
        await expectBadBody();

        testMode = 'missing-changed';
        testButton().click();
        await waitUntil(
            () => page().shadowRoot?.querySelector('.test-result') instanceof HTMLElement
                && page().shadowRoot?.querySelector('.test-error') === null,
            'missing changed flag',
            { timeout: 4000 },
        );
        const card = page().shadowRoot?.querySelector('.test-result');
        if (!(card instanceof HTMLElement)) throw new Error('unchanged result required');
        expect(card.classList.contains('result-changed')).to.equal(false);
        expect(card.textContent).to.contain('Text unchanged — no rules matched');
        expect(card.textContent).to.contain('Хуманитик');
        await shoot(SHOT_FLAG);
    });
});
