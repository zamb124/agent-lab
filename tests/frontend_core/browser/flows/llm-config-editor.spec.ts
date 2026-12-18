/**
 * Smoke: flows-llm-config-editor — расширенные поля + advanced секция.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { modelsListOp } from '../../../../apps/flows/ui/events/resources/models.resource.js';
import { codeDebugOp, codeLspSessionOp } from '../../../../apps/flows/ui/events/resources/code.resource.js';
import { providersListOp } from '../../../../apps/flows/ui/events/resources/providers.resource.js';
import '../../../../apps/flows/ui/components/editors/flows-llm-config-editor.js';
import { qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

describe('flows-llm-config-editor', () => {
    /** @type {typeof platformWs.request | undefined} */
    let originalWsRequest: typeof platformWs.request;

    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus({ factories: [modelsListOp, codeDebugOp, codeLspSessionOp, providersListOp] });
        originalWsRequest = platformWs.request;
        platformWs.request = async (opts) => {
            if (opts.type === 'flows/registry/providers_list_requested') {
                return { items: ['openrouter'] };
            }
            if (opts.type === 'flows/registry/models_list_requested') {
                return { items: ['test-model'] };
            }
            return originalWsRequest.call(platformWs, opts);
        };
    });
    afterEach(() => {
        if (originalWsRequest !== undefined) {
            platformWs.request = originalWsRequest;
        }
        fixtureCleanup();
    });

    const field = (el: TestEl, pos: number) => qs(shadow(el), `.grid > .field:nth-child(${pos}) platform-field`);

    it('ошибка загрузки оставляет enum и текущий выбор, повтор возвращает оба списка', async () => {
        const working = platformWs.request;
        let attempts = 0;
        platformWs.request = async () => {
            attempts++;
            throw new WsTransportError('Offline', 'ws_disconnected');
        };
        const config = { provider: 'linnex_llm', model: 'auto', temperature: 0.25 };
        const el = await fixture<TestEl>(html`<flows-llm-config-editor .config=${config}></flows-llm-config-editor>`);
        await waitUntil(() => shadow(el).querySelector('[role="alert"]') !== null);
        expect(field(el, 2).type).to.equal('enum');
        expect(field(el, 2).value).to.equal('auto');
        expect(field(el, 2).disabled).to.equal(true);
        expect(field(el, 1).disabled).to.equal(true);
        expect(attempts).to.equal(2);
        platformWs.request = working;
        qs(shadow(el), '[role="alert"] platform-button').click();
        await waitUntil(() => !field(el, 2).disabled && !field(el, 1).disabled);
        expect(field(el, 1).config.values).to.deep.include({ value: 'openrouter', label: 'openrouter' });
        expect(field(el, 2).config.values.map((o: {value: string}) => o.value)).to.deep.equal(['auto', 'test-model']);
        const picker = qs(shadow(field(el, 2)), 'platform-field-enum');
        await waitUntil(() => !qs(shadow(picker), 'input').disabled);
        qs(shadow(picker), 'input').focus();
        await elementUpdated(picker);
        expect(qsa(shadow(picker), '[data-enum-value]').map(node => node.dataset.enumValue)).to.deep.equal(['auto', 'test-model']);
        qs(shadow(picker), 'input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        expect(el.config).to.deep.equal(config);
    });

    it('модели основной и резервной конфигурации изолированы при обратном порядке ответов', async () => {
        const working = platformWs.request;
        let finish: (result: unknown) => void = () => { throw new Error('missing request'); };
        platformWs.request = async opts => {
            if (opts.type === 'flows/registry/models_list_requested' && isPlainRecord(opts.payload) && opts.payload.provider === 'first') {
                return new Promise(resolve => { finish = resolve; });
            }
            return working.call(platformWs, opts);
        };
        const first = await fixture<TestEl>(html`<flows-llm-config-editor .config=${{provider: 'first'}}></flows-llm-config-editor>`);
        const second = await fixture<TestEl>(html`<flows-llm-config-editor .config=${{provider: 'second'}}></flows-llm-config-editor>`);
        await waitUntil(() => !field(second, 2).disabled);
        expect(field(first, 2).disabled).to.equal(true);
        finish({ items: [{ value: 'one', label: 'One' }] });
        await waitUntil(() => !field(first, 2).disabled);
        expect(field(first, 2).config.values.at(-1).value).to.equal('one');
        expect(field(second, 2).config.values.at(-1).value).to.equal('test-model');
    });

    it('после reconnect перечитывает только неудавшийся каталог', async () => {
        const working = platformWs.request;
        let providerCalls = 0;
        platformWs.request = async opts => {
            if (opts.type === 'flows/registry/models_list_requested') throw new WsTransportError('Offline');
            providerCalls++;
            return working.call(platformWs, opts);
        };
        const el = await fixture<TestEl>(html`<flows-llm-config-editor .config=${{provider:'openrouter'}}></flows-llm-config-editor>`);
        await waitUntil(() => shadow(el).querySelector('[role="alert"]') !== null);
        expect(field(el, 1).disabled).to.equal(false);
        platformWs.request = async opts => {
            if (opts.type === 'flows/registry/providers_list_requested') providerCalls++;
            return working.call(platformWs, opts);
        };
        getPlatformBus().dispatch(CoreEvents.WS_CONNECTED, { url: 'ws://localhost' });
        await waitUntil(() => !field(el, 2).disabled);
        expect(providerCalls).to.equal(1);
    });

    it('выбирает провайдера и модель из каталога, сохраняя остальные поля', async () => {
        const el = await fixture<TestEl>(html`
            <flows-llm-config-editor .config=${{ provider: 'linnex_llm', model: 'auto', temperature: 0.25 }}></flows-llm-config-editor>
        `);
        el.addEventListener('change', event => {
            if (event instanceof CustomEvent && event.detail.config) el.config = event.detail.config;
        });
        const pick = async (position: number, value: string) => {
            const picker = qs(shadow(field(el, position)), 'platform-field-enum');
            const input = qs<HTMLInputElement>(shadow(picker), 'input');
            await waitUntil(() => !input.disabled);
            input.focus();
            await elementUpdated(picker);
            qs(shadow(picker), `[data-enum-value="${value}"]`).click();
            await elementUpdated(el);
        };
        await pick(1, 'openrouter');
        expect(el.config).to.deep.equal({ provider: 'openrouter', temperature: 0.25 });
        await pick(2, 'test-model');
        expect(el.config).to.deep.equal({ provider: 'openrouter', model: 'test-model', temperature: 0.25 });
    });

    it('пустой каталог блокирует выбор модели и оставляет провайдера доступным', async () => {
        platformWs.request = async opts => ({ items: opts.type === modelsListOp.commandType ? [] : ['openrouter'] });
        const el = await fixture<TestEl>(html`
            <flows-llm-config-editor .config=${{ provider: 'openrouter', model: 'saved' }}></flows-llm-config-editor>
        `);
        await waitUntil(() => shadow(el).querySelector('[role="status"]')?.textContent?.includes(el.t('llm_config_editor.no_models')) === true);
        expect(field(el, 1).disabled).to.equal(false);
        expect(field(el, 2).disabled).to.equal(true);
        expect(field(el, 2).type).to.equal('enum');
        expect(field(el, 2).value).to.equal('saved');
    });

    it('базовые поля провайдер/модель/temperature/max_tokens', async () => {
        const el = await fixture<TestEl>(html`
            <flows-llm-config-editor .config=${{ provider: 'openai', model: 'gpt-4o' }}></flows-llm-config-editor>
        `);
        await elementUpdated(el);
        const fields = qsa(shadow(el), '.grid > .field');
        expect(fields.length).to.be.greaterThanOrEqual(4);
        const numberFields = qsa(shadow(el), 'platform-field[type="number"], platform-field[type="integer"]');
        expect(numberFields.length).to.be.greaterThanOrEqual(2);
    });

    it('advanced секция содержит password+url+seed+reasoning_effort', async () => {
        const el = await fixture<TestEl>(html`
            <flows-llm-config-editor .config=${{ api_key: '@var:K' }}></flows-llm-config-editor>
        `);
        await elementUpdated(el);
        const apiPf = qs(shadow(el), 'platform-field[input-type="password"]');
        expect(apiPf).to.not.be.null;
        const apiInner = qs(shadow(apiPf), 'platform-field-string');
        expect(apiInner).to.not.be.null;
        expect(qs(shadow(apiInner), 'input[type="password"]')).to.not.be.null;
        expect(qs(shadow(el), 'platform-json-editor')).to.not.be.null;
        const enumFields = qsa(shadow(el), 'platform-field[type="enum"]');
        expect(enumFields.length).to.be.greaterThanOrEqual(2);
    });

    it('emit change удаляет ключ при пустом значении провайдера', async () => {
        const el = await fixture<TestEl>(html`
            <flows-llm-config-editor .config=${{ provider: 'openai' }}></flows-llm-config-editor>
        `);
        await elementUpdated(el);
        let last = null;
        el.addEventListener('change', (e) => {
            if ((e as CustomEvent).detail && Object.prototype.hasOwnProperty.call((e as CustomEvent).detail, 'config')) {
                last = (e as CustomEvent).detail;
            }
        });
        const providerPf = qs(shadow(el), '.grid > .field:nth-child(1) platform-field[type="enum"]');
        expect(providerPf).to.not.be.null;
        const providerEnum = qs(shadow(providerPf), 'platform-field-enum');
        expect(providerEnum).to.not.be.null;
        const inp = qs(shadow(providerEnum), 'input.field-pill-enum-input');
        expect(inp).to.not.be.null;
        await waitUntil(() => !inp.disabled);
        inp.focus();
        await elementUpdated(providerEnum);
        const emptyOpt = qs(shadow(providerEnum), '[data-enum-value=""]');
        expect(emptyOpt).to.not.be.null;
        (emptyOpt as TestEl).click();
        await elementUpdated(el);
        expect(last!.config).to.deep.equal({});
    });
});
