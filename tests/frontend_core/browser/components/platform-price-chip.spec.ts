import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import type { BillingQuotes, BillingRate } from '@platform/lib/events/wire/frontend.gen.js';
import { prices, signIn, voicePrices } from '../helpers/company-prices.js';
import { PRICE_REFRESH_MS } from '@platform/lib/utils/company-prices.js';
import { PlatformPriceChip } from '@platform/lib/components/platform-price-chip.js';
import '@platform/lib/components/platform-switch.js';
import { retrievalStages } from '@platform/lib/rag/pack_search_request_options.js';
import '@platform/lib/components/llm/llm-config-editor.js';
import type { PlatformLlmConfigEditor } from '@platform/lib/components/llm/llm-config-editor.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil, nextFrame } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, shadow, settleAnimations, settlePopover } from '../helpers/dom.js';
import { shot } from '../helpers/screenshot.js';

const realRequest = platformWs.request;

function button(el: PlatformPriceChip) { return qs(shadow(el), 'button'); }
function card(el: PlatformPriceChip) { return qs(shadow(el), 'article'); }

describe('Company price chip', function () {
    this.timeout(15000);
    beforeEach(async () => {
        await bootstrapLocalizedTestBus('billing', {});
        await ensureTokensLoaded();
        await setViewport({width: 860, height: 600});
        signIn('Альфа');
        platformWs.request = async () => prices('Альфа', '0.075');
    });

    afterEach(() => {
        fixtureCleanup();
        platformWs.request = realRequest;
        delete document.documentElement.dataset.theme;
    });

    it('keeps the complete amount in view for a full-width billing row with no space on either side', async () => {
        await setViewport({width: 860, height: 600});
        const el = await fixture<PlatformPriceChip>(html`
            <platform-price-chip detailed action="recording"></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'paid');
        button(el).click();
        await waitUntil(() => el.expanded);
        await settlePopover(qs(shadow(el), 'platform-popover'));
        const box = card(el).getBoundingClientRect();
        expect(box.right).to.be.at.most(860);
        expect(box.left).to.be.at.least(0);
        expect(box.top).to.be.at.least(button(el).getBoundingClientRect().bottom);
        expect(box.bottom).to.be.at.most(600);
        expect(qs(card(el), '.example b').getBoundingClientRect().right).to.be.at.most(860);
    });

    it('separates a free plan name from the actual price of a paid operation', async () => {
        platformWs.request = async () => ({ ...prices('Альфа', '0.075'), plan: 'free' });
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip action="recording"></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'paid');
        expect(qs(card(el), '.payer').textContent).to.contain('Альфа · тариф «Бесплатный»');
        expect(qs(card(el), '.primary b').textContent).to.contain('0,075');
    });

    it('keeps decimal rates and coefficients exact without rounding a paid action to zero', async () => {
        const data = prices('Альфа', '0');
        const tiny = '0.000000000000000000000001';
        data.usd_conversion = {rate_date: '2026-01-19', rub_per_usd: '78.8', multiplier: '1.1234567890123456789'};
        data.rates.push(
            {key: 'input', state: 'paid', amount: tiny, example_quantity: null, example_total: null},
            {key: 'usd', state: 'paid', amount: '88.52839497417283949732', example_quantity: null, example_total: null},
        );
        platformWs.request = async () => data;
        const el = await fixture<PlatformPriceChip>(html`
            <platform-price-chip action="model" .modelRoute=${'managed'}></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'variable');
        expect(qs(card(el), '[data-rate=input] b').textContent).to.contain(tiny.replace('.', ','));
        expect(qs(card(el), '[data-rate=usd] b').textContent).to.contain('88,52839497417283949732');
        expect(qs(card(el), '[data-conversion]').textContent).to.contain('1,1234567890123456789');
    });

    it('shows the dated CBR conversion only for a managed charge and clears it on a company switch', async () => {
        const first = prices('Альфа', '0');
        first.usd_conversion = {rate_date: '2026-01-19', rub_per_usd: '78.8', multiplier: '1.2'};
        first.rates.push({key: 'usd', state: 'paid', amount: '94.56', example_quantity: null, example_total: null});
        platformWs.request = async () => first;
        const el = await fixture<PlatformPriceChip>(html`
            <platform-price-chip action="model" .modelRoute=${'managed'}></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'variable');
        expect(qs(card(el), '[data-rate="usd"] b').textContent).to.contain('94,56');
        button(el).click();
        await waitUntil(() => el.expanded);
        await settlePopover(qs(shadow(el), 'platform-popover'));
        const range = document.createRange();
        range.selectNodeContents(qs(card(el), '[data-rate="usd"] b'));
        expect(range.getClientRects()).to.have.length(1);
        const terms = qs(card(el), '[data-conversion]').textContent;
        expect(terms).to.contain('Курс ЦБ на 19.01.2026').and.contain('78,80').and.contain('× 1,2');
        for (const route of ['free', 'byok'] as const) {
            el.modelRoute = route;
            await elementUpdated(el);
            expect(card(el).querySelector('[data-conversion]')).to.equal(null);
            expect(card(el).textContent).not.to.contain('94,56');
        }
        const second = prices('Бета', '0');
        second.rates.push({key: 'usd', state: 'unavailable', amount: null, example_quantity: null, example_total: null});
        platformWs.request = async () => second;
        el.modelRoute = 'managed';
        signIn('Бета');
        await waitUntil(() => button(el).dataset.mode === 'unavailable');
        expect(card(el).textContent).to.contain('Бета').and.not.contain('78,80').and.not.contain('94,56');
        expect(card(el).querySelector('[data-conversion]')).to.equal(null);
    });

    it('refuses USD amounts without valid conversion terms while keeping confirmed token prices', async () => {
        const response = prices('Альфа', '0');
        response.rates.push(
            {key: 'input', state: 'paid', amount: '0.002', example_quantity: 1000, example_total: '2'},
            {key: 'usd', state: 'paid', amount: '94.56', example_quantity: null, example_total: null},
        );
        response.usd_conversion = {rate_date: '2026-02-31', rub_per_usd: '78.8', multiplier: '1.2'};
        platformWs.request = async () => response;
        const el = await fixture<PlatformPriceChip>(html`
            <platform-price-chip action="model" .modelRoute=${'managed'}></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'variable');
        expect(qs(card(el), '[data-rate="input"] b').textContent).to.contain('0,002');
        expect(qs(card(el), '[data-rate="usd"] b').textContent).to.contain('Цена недоступна');
        expect(card(el).textContent).not.to.contain('94,56');
        expect(card(el).querySelector('[data-conversion]')).to.equal(null);
    });

    it('recomputes the actual search stages on every draft change, including platform defaults', async () => {
        const result = prices('Альфа', '0');
        result.rates.push(
            {key: 'embedding', state: 'paid', amount: '0.0234', example_quantity: 1000, example_total: '23.4'},
            {key: 'rerank', state: 'paid', amount: '0.0025', example_quantity: 1000, example_total: '2.5'},
        );
        platformWs.request = async () => result;
        const defaults = {channels: {semantic: true, lexical: true}, rerank: false};
        const panel = {retrievalMode: 'lexical', rerank: 'false', rrfK: '-'};
        const el = await fixture<PlatformPriceChip>(html`
            <platform-price-chip action="retrieval" .retrieval=${retrievalStages(panel, defaults)}></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'free');
        button(el).click();
        await elementUpdated(el);
        expect(card(el).querySelector('.primary')).to.equal(null);
        expect(card(el).textContent).to.contain('Поиск по словам');
        el.retrieval = retrievalStages({...panel, rerank: true}, defaults);
        await elementUpdated(el);
        expect(button(el).dataset.mode).to.equal('paid');
        expect(card(el).textContent).to.contain('0,0025').and.not.contain('0,0234');
        el.retrieval = retrievalStages({...panel, usePlatformDefaults: true, rerank: true}, defaults);
        await elementUpdated(el);
        expect(card(el).textContent).to.contain('0,0234').and.not.contain('0,0025');
        el.retrieval = retrievalStages({}, null);
        await elementUpdated(el);
        expect(button(el).dataset.mode).to.equal('unavailable');
        expect(card(el).textContent).not.to.contain('0,0234');
    });

    it('itemizes conditional model stages once and never bills a free model as a managed one', async () => {
        const result = prices('Альфа', '0');
        Object.assign(result.model_routes, {llm_summarize: 'managed', llm_vision: 'byok', llm_format_markdown: 'free'});
        result.rates.push(
            {key: 'input', state: 'paid', amount: '0.000023', example_quantity: 1000, example_total: '0.023'},
            {key: 'embedding', state: 'paid', amount: '0.003', example_quantity: 1000, example_total: '3'},
            {key: 'rerank', state: 'free', amount: '0', example_quantity: 1000, example_total: '0'},
        );
        platformWs.request = async () => result;
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip action="analysis"></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'free');
        button(el).click();
        await elementUpdated(el);
        const routes = () => Array.from(card(el).querySelectorAll('[data-model-stage]'), row => row.getAttribute('data-route'));
        expect(routes()).to.deep.equal(['free']);
        expect(card(el).querySelector('[data-rate]')).to.equal(null);
        el.withAttachments = true;
        await elementUpdated(el);
        expect(routes()).to.deep.equal(['free', 'managed', 'byok']);
        expect(button(el).dataset.mode).to.equal('variable');
        expect(card(el).querySelectorAll('[data-rate="input"]')).to.have.length(1);
        expect(card(el).textContent).to.contain('0,000023').and.not.contain('price.');
        el.action = 'summary';
        await elementUpdated(el);
        expect(routes()).to.deep.equal(['managed']);
        for (const action of ['formatting', 'indexing', 'reflect']) {
            el.action = action;
            await elementUpdated(el);
            expect(routes()).to.deep.equal([action === 'indexing' ? 'byok' : 'free']);
            expect(button(el).dataset.mode).to.equal('paid');
            expect(card(el).textContent).to.contain('0,003').and.not.contain('0,000023');
            expect(card(el).querySelectorAll('[data-rate="rerank"]')).to.have.length(action === 'reflect' ? 1 : 0);
        }
    });

    it('shows free, paid and model-specific choices before saving and clears them across scopes', async () => {
        const result = prices('Альфа', '0');
        const free: BillingRate = {key: 'rerank', state: 'free', amount: '0', example_quantity: 1000, example_total: '0'};
        const paid: BillingRate = {key: 'rerank', state: 'paid', amount: '0.007', example_quantity: 1000, example_total: '7'};
        result.provider_options.inference?.push(free);
        result.provider_options.cloud_ru?.push(paid);
        result.rerank_models.cloud_ru = {promo: free, pro: {...paid, amount: '0.0123', example_total: '12.3'}};
        platformWs.request = async () => result;
        const catalog = [
            {value: 'inference', label: 'Local', models: ['local']},
            {value: 'cloud_ru', label: 'Cloud', models: ['promo', 'standard', 'pro']},
        ];
        const editor = await fixture<PlatformLlmConfigEditor>(html`
            <platform-llm-config-editor capability="rerank" .providerCatalog=${catalog}
                .config=${{provider: 'cloud_ru', model: 'promo'}}></platform-llm-config-editor>`);
        const chip = qs<PlatformPriceChip>(shadow(editor), 'platform-price-chip');
        await waitUntil(() => button(chip).dataset.mode === 'free');
        const options = () => editor._modelOptionsForProvider('cloud_ru').map(item => item.badge);
        expect(options().map(item => item?.label)).to.deep.equal(['Бесплатно', 'Платно', 'Платно']);
        expect(options()[1]?.hint).to.contain('0,007');
        expect(options()[2]?.hint).to.contain('0,0123');
        expect(editor._providerEnumConfig().values.map(item => item.badge?.label))
            .to.deep.equal(['Бесплатно', 'Зависит от модели']);
        for (const [model, price] of [['pro', '0,0123'], ['standard', '0,007']] as const) {
            editor.config = {provider: 'cloud_ru', model};
            await elementUpdated(editor);
            await elementUpdated(chip);
            expect(button(chip).dataset.mode).to.equal('paid');
            expect(card(chip).textContent).to.contain(price);
        }
        editor.config = {provider: 'cloud_ru', model: ''};
        await elementUpdated(editor);
        await elementUpdated(chip);
        expect(button(chip).dataset.mode).to.equal('unavailable');
        editor.costOrigin = 'company';
        await elementUpdated(editor);
        await elementUpdated(chip);
        expect(button(chip).dataset.mode).to.equal('external');
        expect(card(chip).textContent).not.to.contain('0,007');
        editor.costOrigin = 'platform';
        signIn('Бета');
        await elementUpdated(editor);
        expect(options()).to.deep.equal([undefined, undefined, undefined]);
        expect(card(chip).textContent).not.to.contain('Альфа');
    });

    it('keeps the chat default separate from metered alternatives and hides it outside chat pricing', async () => {
        const result = prices('Альфа', '0.075');
        result.rates.push({key: 'input', state: 'paid', amount: '0.001234', example_quantity: 1000, example_total: '1.234'});
        platformWs.request = async () => result;
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip detailed action="model"></platform-price-chip>`);
        await waitUntil(() => button(el).getAttribute('data-mode') === 'variable');
        button(el).click();
        await elementUpdated(el);
        const info = () => card(el).querySelector('[data-chat-default]');
        expect(info()?.getAttribute('data-chat-default')).to.equal('free');
        expect(info()?.textContent).to.include('Бесплатно');
        expect(card(el).textContent).to.include('0,001234');
        el.detailed = false;
        await elementUpdated(el);
        expect(info()).to.equal(null);
        el.action = 'employee';
        await elementUpdated(el);
        expect(info()?.getAttribute('data-chat-default')).to.equal('free');
        el.action = 'evaluation';
        await elementUpdated(el);
        expect(info()).to.equal(null);
    });

    it('resolves inherited routes by capability, then respects explicit pins without leaking other prices', async () => {
        const result = prices('Альфа', '0.075');
        result.model_routes.llm_summarize = 'byok';
        result.rates.push({key: 'input', state: 'paid', amount: '0.03', example_quantity: 1000, example_total: '30'});
        platformWs.request = async () => result;
        const el = await fixture<PlatformPriceChip>(html`
            <platform-price-chip action="model" .modelRoute=${'inherit'}></platform-price-chip>`);
        const mode = () => button(el).getAttribute('data-mode');
        await waitUntil(() => mode() === 'free');
        button(el).click();
        await elementUpdated(el);
        expect(card(el).textContent).not.to.include('0,03');
        el.capability = 'llm_summarize';
        await elementUpdated(el);
        expect(mode()).to.equal('external');
        expect(card(el).textContent).not.to.include('0,03');
        el.capability = 'llm_chat';
        el.modelRoute = 'managed';
        await elementUpdated(el);
        expect(mode()).to.equal('variable');
        expect(card(el).textContent).to.include('0,03');
        el.modelRoute = 'unavailable';
        await elementUpdated(el);
        expect(mode()).to.equal('unavailable');
        expect(card(el).textContent).not.to.include('0,03');
    });

    it('shares one read for a form, shows the company rate and never toggles the setting', async () => {
        let calls = 0;
        platformWs.request = async request => {
            expect(request.type).to.equal('frontend/billing/quotes_requested');
            expect(request.payload).to.deep.equal({});
            calls++;
            return prices('Альфа', '0.075');
        };
        const stage = await fixture<HTMLElement>(html`
            <section style="box-sizing:border-box;padding:32px;width:810px;height:520px;background:var(--bg-primary);font-family:var(--font-sans);color:var(--text-primary)">
                <div style="background:var(--glass-solid-strong);padding:24px;border-radius:20px">
                    <div style="display:flex;align-items:center;gap:12px">
                        <strong>Запись встречи</strong>
                        <platform-price-chip action="recording"></platform-price-chip>
                        <platform-switch style="margin-inline-start:auto" aria-label="Запись встречи"></platform-switch>
                    </div>
                    <div style="margin-top:24px">Речь в чат <platform-price-chip action="speech"></platform-price-chip></div>
                    <div style="margin-top:24px">Расшифровка <platform-price-chip action="stt"></platform-price-chip></div>
                </div>
            </section>`);
        const el = qs<PlatformPriceChip>(stage, '[action=recording]');
        const speech = qs<PlatformPriceChip>(stage, '[action=speech]');
        const stt = qs<PlatformPriceChip>(stage, '[action=stt]');
        expect(el).to.be.instanceOf(PlatformPriceChip);
        await waitUntil(() => button(el).dataset.mode === 'paid');
        expect(button(speech).dataset.mode).to.equal('paid');
        expect(button(stt).dataset.mode).to.equal('free');
        expect(card(speech).textContent).to.include('0,03');
        expect(card(speech).textContent).to.include('Распознавание');
        button(el).dispatchEvent(new PointerEvent('pointerenter', {pointerType: 'mouse'}));
        await waitUntil(() => el.expanded);
        expect(card(el).textContent).to.include('Альфа');
        expect(card(el).textContent).to.include('0,075');
        expect(card(el).textContent).to.include('1,5');
        for (const theme of ['light', 'dark']) {
            document.documentElement.dataset.theme = theme;
            await settleAnimations(el);
            await shot(stage, `/tmp/platform-price-${theme}.png`);
        }
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !el.expanded);
        button(el).focus();
        await waitUntil(() => el.expanded);
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !el.expanded);
        expect(el.shadowRoot?.activeElement).to.equal(button(el));
        expect(stage.querySelector('platform-switch')?.hasAttribute('checked')).to.equal(false);
        expect(calls).to.equal(1);
    });

    it('shows precise usage rates in English and does not add alternative billing methods', async () => {
        await bootstrapLocalizedTestBus('billing', {}, 'en');
        signIn('Retail');
        const result = prices('Retail', '0.075');
        result.rates = [
            { key: 'input', state: 'paid', amount: '0.00000065', example_quantity: 1000, example_total: '0.00065' },
            { key: 'output', state: 'paid', amount: '0.000014', example_quantity: 1000, example_total: '0.014' },
            { key: 'usd', state: 'unavailable', amount: null, example_quantity: null, example_total: null },
        ];
        platformWs.request = async () => result;
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip action="model" detailed></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'variable');
        expect(button(el).textContent).to.include('Usage-based');
        expect(Array.from(card(el).querySelectorAll('[data-rate]'), row => row.getAttribute('data-rate')))
            .to.deep.equal(['input', 'output', 'usd']);
        expect(qs(card(el), '[data-chat-default]').textContent).to.include('Default chat model');
        expect(card(el).textContent).to.include('0.00000065');
        expect(card(el).textContent).to.include('0.000014');
        expect(card(el).textContent).to.include('per token');
        expect(card(el).textContent).to.include('Price unavailable');
        expect(card(el).querySelector('.example')).to.equal(null);
        expect(card(el).textContent).not.to.include('price.');
    });

    it('does not present a recording as paid when only the call is charged', async () => {
        platformWs.request = async () => prices('Альфа', '0');
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip action="recording" detailed></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'free');
        expect(card(el).querySelector('.primary b')?.textContent?.trim()).to.match(/^0\s*₽$/);
        expect(card(el).querySelector('.line b')?.textContent).to.include('0,015');
    });

    it('refreshes closed chips once per tab after an external rate change and releases the last timer', async () => {
        const browser: Window = window;
        const realTimer = browser.setTimeout;
        const realClear = browser.clearTimeout;
        const deadlines = new Map<number, () => void>();
        let requests = 0;
        platformWs.request = async () => prices('Альфа', ++requests === 1 ? '0' : '0.075');
        try {
            browser.setTimeout = (handler, ms, ...args) => {
                const id = realTimer(handler, ms, ...args);
                if (typeof handler === 'function' && ms && ms > PRICE_REFRESH_MS - 1000 && ms <= PRICE_REFRESH_MS) {
                    deadlines.set(id, () => handler());
                }
                return id;
            };
            browser.clearTimeout = id => {
                if (id !== undefined) deadlines.delete(id);
                realClear(id);
            };
            const form = await fixture(html`<div>
                <platform-price-chip action="recording"></platform-price-chip>
                <platform-price-chip compact action="recording"></platform-price-chip>
                <platform-price-chip restricted action="recording"></platform-price-chip>
            </div>`);
            const [a, b, guest] = form.querySelectorAll<PlatformPriceChip>('platform-price-chip');
            if (!a || !b || !guest) throw new Error('All chips are required');
            await waitUntil(() => [a, b].every(el => button(el).dataset.mode === 'free'));
            expect(requests).to.equal(1);
            expect(deadlines.size).to.equal(1);
            a.remove();
            const deadline = deadlines.entries().next().value;
            if (!deadline) throw new Error('Lost refresh when first reader disconnected');
            browser.clearTimeout(deadline[0]);
            deadline[1]();
            await waitUntil(() => button(b).dataset.mode === 'paid');
            expect(b.expanded).to.equal(false);
            expect(button(guest).dataset.mode).to.equal('restricted');
            expect(requests).to.equal(2);
            expect(deadlines.size).to.equal(1);
            b.remove();
            expect(deadlines.size).to.equal(0);
        } finally {
            browser.setTimeout = realTimer;
            browser.clearTimeout = realClear;
        }
    });

    it('discards the previous company request even when its reply is last', async () => {
        const pending: Array<(q: BillingQuotes) => void> = [];
        platformWs.request = () => new Promise(resolve => pending.push(resolve));
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip action="recording"></platform-price-chip>`);
        await waitUntil(() => pending.length === 1);
        signIn('Бета');
        await waitUntil(() => pending.length === 2);
        const [first, second] = pending;
        if (!first || !second) throw new Error('Two company requests required');
        second(prices('Бета', '0'));
        await waitUntil(() => card(el).textContent?.includes('Бета'));
        first(prices('Альфа', '0.075'));
        await nextFrame();
        expect(button(el).dataset.mode).to.equal('free');
        expect(card(el).textContent).not.to.include('Альфа');
        expect(card(el).textContent).not.to.include('0,075');
        getPlatformBus().dispatch(CoreEvents.AUTH_LOGGED_OUT, {});
        await elementUpdated(el);
        expect(card(el).textContent).not.to.include('Бета');
        expect(button(el).dataset.mode).to.equal('restricted');
    });

    it('rejects a response for a different session and distinguishes a transport error from a free price', async () => {
        platformWs.request = async () => ({ ...prices('Альфа', '0.075'), user_id: 'other' });
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip action="recording"></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'unavailable');
        expect(card(el).textContent).not.to.include('0,075');
        platformWs.request = async () => { throw new WsTransportError('offline', 'ws_disconnected'); };
        signIn('Бета');
        await waitUntil(() => button(el).dataset.mode === 'unavailable');
        expect(card(el).textContent).not.to.include('Бесплатно');
    });

    it('does not request company pricing as a guest and updates the voice draft without copying prices', async () => {
        let calls = 0;
        platformWs.request = async () => { calls++; return prices('Альфа', '0.075'); };
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip restricted action="stt"></platform-price-chip>`);
        expect(calls).to.equal(0);
        expect(button(el).dataset.mode).to.equal('restricted');
        button(el).click();
        await waitUntil(() => el.expanded);
        await nextFrame();
        expect(el.expanded).to.equal(true);
        expect(card(el).textContent).not.to.include('Альфа');
        expect(calls).to.equal(0);
        el.restricted = false;
        await waitUntil(() => button(el).dataset.mode === 'free');
        el.provider = 'cloud_ru';
        await elementUpdated(el);
        expect(card(el).textContent).to.include('0,012');
        el.external = true;
        await elementUpdated(el);
        expect(button(el).dataset.mode).to.equal('external');
        expect(card(el).textContent).not.to.include('0,012');
        expect(calls).to.equal(1);
    });

    it('prices a voice session by its effective providers, clearing stale rates on branch or payer changes', async () => {
        await setViewport({width: 360, height: 640});
        platformWs.request = async () => voicePrices('Альфа');
        const el = await fixture<PlatformPriceChip>(html`
            <platform-price-chip compact action="voice" .companyId=${'Альфа'}></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'free');
        el.voiceProviders = { stt: 'cloud_ru' };
        await elementUpdated(el);
        expect(button(el).dataset.mode).to.equal('paid');
        expect([...card(el).querySelectorAll('[data-rate]')].map(row => row.getAttribute('data-rate')))
            .to.deep.equal(['stt', 'tts', 'vad']);
        expect(qs(card(el), '[data-rate=stt] b').textContent).to.contain('0,012');
        button(el).click();
        await waitUntil(() => el.expanded);
        await settlePopover(qs(shadow(el), 'platform-popover'));
        expect(card(el).getBoundingClientRect().right).to.be.at.most(360);
        expect(card(el).scrollWidth).to.be.at.most(card(el).clientWidth + 1);
        await shot(card(el), '/tmp/flows-voice-360.png');
        el.voiceProviders = { stt: 'unknown' };
        await elementUpdated(el);
        expect(button(el).dataset.mode).to.equal('unavailable');
        expect(card(el).textContent).not.to.contain('0,012');
        el.voiceProviders = { stt: 'inference' };
        await elementUpdated(el);
        expect(button(el).dataset.mode).to.equal('free');
        el.companyId = 'Бета';
        await elementUpdated(el);
        expect(card(el).querySelector('.payer')).to.equal(null);
        expect(card(el).querySelector('[data-rate]')).to.equal(null);
        expect(button(el).dataset.mode).not.to.equal('free');
    });

    it('inherits the saved voice payer only for the matching provider and distinguishes editing a key', async () => {
        const response = prices('Альфа', '0.075');
        response.speech_sources = { stt: 'cloud_ru' };
        response.rates = [{
            key: 'stt', state: 'external', amount: null, example_quantity: null, example_total: null,
        }];
        platformWs.request = async () => response;
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip provider="cloud_ru" action="stt"></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'external');
        expect(card(el).textContent).not.to.include('0,012');
        el.draft = true;
        await elementUpdated(el);
        expect(button(el).dataset.mode).to.equal('paid');
        expect(card(el).textContent).to.include('0,012');
        el.provider = 'inference';
        el.draft = false;
        await elementUpdated(el);
        expect(button(el).dataset.mode).to.equal('free');
        el.provider = 'unknown';
        await elementUpdated(el);
        expect(button(el).dataset.mode).to.equal('unavailable');
    });

    it('drops the old price immediately while an admin edit is rechecked, including a failed refresh', async () => {
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip action="recording"></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'paid');
        let fail: (error: Error) => void = () => { throw new Error('No request'); };
        platformWs.request = () => new Promise((_resolve, reject) => { fail = reject; });
        getPlatformBus().dispatch('frontend/admin_billing_company_prices_update/succeeded', { result: {} });
        await waitUntil(() => button(el).dataset.mode === 'loading');
        expect(card(el).textContent).not.to.include('0,075');
        fail(new WsTransportError('offline', 'ws_disconnected'));
        await waitUntil(() => button(el).dataset.mode === 'unavailable');
        expect(card(el).textContent).not.to.include('0,075');
    });

    it('keeps the popover inside a narrow viewport and refreshes on a plan change', async () => {
        await setViewport({width: 320, height: 560});
        const el = await fixture<PlatformPriceChip>(html`<platform-price-chip action="recording"></platform-price-chip>`);
        await waitUntil(() => button(el).dataset.mode === 'paid');
        await executeServerCommand('activate-button', {
            name: button(el).getAttribute('aria-label'), touch: navigator.maxTouchPoints > 0,
        });
        await waitUntil(() => el.expanded);
        await settlePopover(qs(shadow(el), 'platform-popover'));
        const rect = card(el).getBoundingClientRect();
        expect(rect.left).to.be.at.least(0);
        expect(rect.width).to.be.greaterThan(220);
        expect(rect.right).to.be.at.most(320);
        expect(rect.bottom).to.be.at.most(560);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/platform-price-320.png', x: 0, y: 0, width: 320, height: 460,
        });
        platformWs.request = async () => prices('Альфа', '0');
        getPlatformBus().dispatch('frontend/billing_plan_change/succeeded', { result: {} });
        await waitUntil(() => button(el).dataset.mode === 'free');
        expect(card(el).textContent).not.to.include('0,075');
    });
});
