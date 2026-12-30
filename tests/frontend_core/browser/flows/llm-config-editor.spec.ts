/**
 * Smoke: flows-llm-config-editor — расширенные поля + advanced секция.
 */

import { executeServerCommand, sendKeys, setViewport } from '@web/test-runner-commands';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import ru from '../../../../core/i18n/translations/ru/flows.json' with { type: 'json' };
import en from '../../../../core/i18n/translations/en/flows.json' with { type: 'json' };
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { secretsVariablesResource } from '@platform/lib/events/resources/secrets-variables.resource.js';
import { modelsListOp } from '../../../../apps/flows/ui/events/resources/models.resource.js';
import { codeDebugOp, codeLspSessionOp } from '../../../../apps/flows/ui/events/resources/code.resource.js';
import { providersListOp } from '../../../../apps/flows/ui/events/resources/providers.resource.js';
import '../../../../apps/flows/ui/components/editors/flows-llm-config-editor.js';
import { ensureTokensLoaded, qs, qsa, settleAnimations, shadow, type TestEl } from '../helpers/dom.js';

async function openedOptions(picker: Element) {
    await elementUpdated(picker);
    const popover = qs(shadow(picker), 'platform-popover');
    await waitUntil(() => popover.matches(':popover-open'));
    await Promise.all([settleAnimations(popover), settleAnimations(qs(shadow(popover), '.surface'))]);
}

describe('flows-llm-config-editor', () => {
    /** @type {typeof platformWs.request | undefined} */
    let originalWsRequest: typeof platformWs.request;

    function loadLocale(locale: 'ru' | 'en') {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
            locale, bundle: { ...bus.getState().i18n.translations[locale], platform: locale === 'ru' ? platformRu : platformEn,
                flows: locale === 'ru' ? ru : en },
        }, { source: 'system' });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'flows' }, { source: 'system' });
        expect(bus.getState().i18n.locale).to.equal(locale);
    }

    before(() => ensureTokensLoaded());

    beforeEach(() => {
        resetPlatformState();
        setDefaultI18nNamespace('flows');
        bootstrapTestBus({ factories: [secretsVariablesResource, modelsListOp, codeDebugOp, codeLspSessionOp, providersListOp] });
        originalWsRequest = platformWs.request;
        platformWs.request = async (opts) => {
            if (opts.type === 'flows/registry/providers_list_requested') {
                return { items: [
                    { value: 'openrouter', label: 'OpenRouter' }, { value: 'custom:lab', label: 'Lab' },
                    { value: 'linnex_llm', label: 'Linnex LLMs' }, { value: 'first', label: 'First' }, { value: 'second', label: 'Second' },
                ] };
            }
            if (opts.type === 'flows/registry/models_list_requested') {
                if (isPlainRecord(opts.payload) && opts.payload.provider === 'linnex_llm') {
                    return { items: [{ value: 'free', label: 'Free' }, 'test-model'] };
                }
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

    it('opens the matching locked connection from search without committing an exact available name', async () => {
        loadLocale('en');
        let loads = 0;
        platformWs.request = async opts => {
            if (opts.type !== 'flows/registry/providers_list_requested') return { items: ['saved'] };
            loads++;
            return { items: [
                { value: 'openai', label: 'OpenAI' }, { value: 'custom:available', label: 'Lab' },
                { value: 'custom:lab-team', label: 'Lab Team', unavailable_reason: 'disabled' },
            ] };
        };
        const config = { provider: 'openai', model: 'saved', temperature: 0.2 };
        const el = await fixture<TestEl>(html`<flows-llm-config-editor .config=${config}></flows-llm-config-editor>`);
        const changes: unknown[] = [];
        el.addEventListener('change', e => changes.push((e as CustomEvent).detail));
        await waitUntil(() => loads > 0 && Boolean(shadow(el).querySelector('.connection provider-settings-link')));
        const picker = qs(shadow(field(el, 1)), 'platform-field-enum');
        const input = qs<HTMLInputElement>(shadow(picker), 'input');
        await waitUntil(() => !input.disabled && input.value === 'OpenAI');
        input.focus();
        await waitUntil(() => Boolean(shadow(picker).querySelector('.enum-blocked')));
        input.value = 'Lab';
        input.dispatchEvent(new InputEvent('input', { bubbles: true }));
        await openedOptions(picker);
        const link = qs(shadow(qs(shadow(picker), '.enum-blocked provider-settings-link')), 'a');
        expect(link.getAttribute('href')).to.equal('/ai-router/providers?provider=lab-team');
        const before = loads;
        let opened = false;
        link.addEventListener('click', e => { e.preventDefault(); opened = true; });
        if (matchMedia('(pointer: coarse)').matches) {
            const rect = link.getBoundingClientRect();
            await executeServerCommand('tap-control', { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 });
        } else {
            await sendKeys({ press: 'Tab' });
            expect(link.matches(':focus')).to.equal(true);
            await sendKeys({ press: 'Enter' });
        }
        await waitUntil(() => opened);
        link.blur();
        input.blur();
        await waitUntil(() => !link.isConnected);
        expect(link.isConnected).to.equal(false);
        window.dispatchEvent(new Event('focus'));
        await waitUntil(() => loads > before);
        expect(input.value).to.equal('OpenAI');
        expect(changes).to.deep.equal([]);
        expect(el.config).to.deep.equal(config);
    });

    for (const [width, locale, theme] of [[390, 'ru', 'light'], [320, 'en', 'dark'], [960, 'ru', 'dark']] as const) {
        it(`protects locked catalog choices on click, Enter and exact blur at ${width}px`, async function () {
            this.timeout(20_000);
            const viewport = { width: innerWidth, height: innerHeight };
            const css = document.body.style.cssText;
            try {
                document.documentElement.dataset.theme = theme;
                if (width === 320) document.documentElement.style.fontSize = '125%';
                document.body.style.cssText = 'margin:0;padding:16px;box-sizing:border-box;min-height:100vh;background:var(--bg-primary);color:var(--text-primary);font-family:var(--font-sans)';
                await setViewport({ width, height: 720 });
                loadLocale(locale);
                platformWs.request = async opts => opts.type.startsWith('secrets/') ? { items: [] }
                    : opts.type === 'flows/registry/providers_list_requested'
                    ? { items: [{ value: 'openai', label: 'OpenAI' }, { value: 'anthropic', label: 'Anthropic', unavailable_reason: 'not_connected' },
                        { value: 'custom:team', label: 'Linnex Lab' }] }
                    : { items: ['GPT-5.2', { value: 'old', label: 'Archive Chat', unavailable_reason: 'disabled' },
                        { value: 'batch', label: 'Research Preview', unavailable_reason: 'unavailable' }] };
                const config = { provider: 'openai', model: 'old', extra_request_body: { custom: true }, temperature: 0.2 };
                const el = await fixture<TestEl>(html`<flows-llm-config-editor .config=${config}></flows-llm-config-editor>`);
                const changes: unknown[] = [];
                el.addEventListener('change', e => changes.push((e as CustomEvent).detail.config));
                await waitUntil(() => Boolean(shadow(el).querySelector('.connection[role=status] platform-icon')));
                const link = qs(shadow(qs(shadow(el), 'provider-settings-link')), 'a');
                expect(link.getAttribute('href')).to.equal('/ai-router/providers?capability=llm_chat&builtin=openai');
                expect(link.getAttribute('target')).to.equal('_blank');
                expect(field(el, 2).value).to.equal('old');
                expect(qs(shadow(el), '.connection').textContent).to.include(locale === 'ru' ? 'Модель отключена' : 'Model disabled');
                expect(shadow(el).querySelectorAll('provider-settings-link')).to.have.length(1);
                expect(shadow(el).querySelector('.connection provider-settings-link')).to.exist;
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/lr8-saved-${width}.png`, x: 0, y: 0, width, height: 720,
                });
                for (const [pos, blocked, last] of [[2, 'old', 'GPT-5.2'], [1, 'anthropic', 'custom:team']] as const) {
                    const picker = qs(shadow(field(el, pos)), 'platform-field-enum');
                    const input = qs<HTMLInputElement>(shadow(picker), 'input');
                    input.focus();
                    await elementUpdated(picker);
                    const row = qs(shadow(picker), `[data-enum-value="${blocked}"]`);
                    expect(row.getAttribute('aria-disabled')).to.equal('true');
                    expect(row.querySelector('small')?.textContent).to.be.ok;
                    expect(row.querySelector('.enum-option-badge')).to.equal(null);
                    const badge = qs(shadow(picker), `[data-enum-value="${last}"] .enum-option-badge`);
                    expect(badge.getAttribute('data-tone')).to.equal(pos === 1 ? 'neutral' : 'accent');
                    expect(badge.getAttribute('title')).to.be.ok;
                    const labels = locale === 'ru' ? ['Свой ключ', 'По тарифу'] : ['Own key', 'Metered'];
                    expect(badge.textContent).to.equal(labels[pos - 1]);
                    expect(row.closest('[role="listbox"]')).to.equal(null);
                    if (pos === 1) {
                        const gear = qs(shadow(qs(shadow(picker), '.enum-blocked provider-settings-link')), 'a');
                        expect(gear.getAttribute('href')).to.equal('/ai-router/providers?capability=llm_chat&builtin=anthropic');
                        expect(gear.getAttribute('aria-label')).to.include('Anthropic');
                        expect(gear.getBoundingClientRect().height).to.be.at.least(44);
                    }
                    await openedOptions(picker);
                    await executeServerCommand('review-screenshot', {
                        path: `/tmp/lr8-node-${pos}-${width}.png`, x: 0, y: 0, width, height: 720,
                    });
                    expect(document.documentElement.scrollWidth).to.be.at.most(width + 1);
                    row.click();
                    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }));
                    await elementUpdated(picker);
                    expect(qs(shadow(picker), '[data-active]').dataset.enumValue).to.equal(last);
                    input.value = blocked;
                    input.dispatchEvent(new InputEvent('input', { bubbles: true }));
                    await elementUpdated(picker);
                    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
                    input.blur();
                    await waitUntil(() => input.getAttribute('aria-expanded') === 'false' && !row.isConnected);
                    expect(changes).to.deep.equal([]);
                }
                const provider = qs(shadow(field(el, 1)), 'platform-field-enum');
                const input = qs<HTMLInputElement>(shadow(provider), 'input');
                input.focus();
                input.value = 'Linnex';
                input.dispatchEvent(new InputEvent('input', { bubbles: true }));
                await elementUpdated(provider);
                qs(shadow(provider), '[data-enum-value="custom:team"]').click();
                input.blur();
                expect(changes).to.deep.equal([{ provider: 'custom:team', temperature: 0.2 }]);
                el.config = { provider: 'custom:team', model: 'GPT-5.2', temperature: 0.2 };
                await waitUntil(() => shadow(el).querySelector('.connection')?.textContent?.includes('BYOK') === true);
                await waitUntil(() => input.value === 'Linnex Lab' && input.getAttribute('aria-expanded') === 'false');
                expect(input.value).to.equal('Linnex Lab');
                expect(input.getAttribute('aria-expanded')).to.equal('false');
                const model = qs(shadow(field(el, 2)), 'platform-field-enum');
                await waitUntil(() => qs<HTMLInputElement>(shadow(model), 'input').value === 'GPT-5.2');
                expect(document.documentElement.scrollWidth).to.be.at.most(width + 1);
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/lr12-byok-${width}.png`, x: 0, y: 0, width, height: 720,
                });
            } finally {
                document.body.style.cssText = css;
                document.documentElement.style.removeProperty('font-size');
                delete document.documentElement.dataset.theme;
                await setViewport(viewport);
            }
        });
    }

    it('never infers a provider from a lone model field or accepts unknown options', async () => {
        const changes: unknown[] = [];
        const config = { model: 'openrouter:vendor/primary', temperature: 0.25 };
        const el = await fixture<TestEl>(html`<flows-llm-config-editor .config=${config} .allowInheritance=${true}
            @change=${(e: CustomEvent) => changes.push(e.detail.config)}></flows-llm-config-editor>`);
        await waitUntil(() => !field(el, 1).disabled && !!shadow(el).querySelector('.connection platform-icon'));
        expect(qs(shadow(el), '.connection').textContent).to.match(/неполный выбор|Incomplete selection/);
        for (const value of ['unknown', null]) {
            field(el, 1).dispatchEvent(new CustomEvent('change', { detail: { value } }));
        }
        expect(changes).to.be.empty;
        field(el, 1).dispatchEvent(new CustomEvent('change', { detail: { value: '' } }));
        expect(changes).to.deep.equal([{ temperature: 0.25 }]);
    });

    it('refreshes both catalogs without changing an unsaved node when returning from provider setup', async () => {
        loadLocale('ru');
        const config = { provider: 'custom:lab', model: 'nova', temperature: 0.25 };
        const el = await fixture<TestEl>(html`<flows-llm-config-editor .config=${config}></flows-llm-config-editor>`);
        await waitUntil(() => !field(el, 2).disabled && !field(el, 1).disabled);
        expect(qs(shadow(el), '.connection').textContent).to.match(/Модели больше нет|Model no longer listed/);
        const anchor = qs(shadow(qs(shadow(el), 'provider-settings-link')), 'a');
        expect(anchor.getAttribute('href')).to.equal('/ai-router/providers?provider=lab');
        const calls: string[] = [];
        const changes: Event[] = [];
        el.addEventListener('change', event => changes.push(event));
        platformWs.request = async opts => {
            calls.push(opts.type);
            return { items: opts.type.includes('providers_list') ? [{ value: 'custom:lab', label: 'Lab' }] : ['nova', 'new'] };
        };
        anchor.addEventListener('click', event => event.preventDefault(), { once: true });
        anchor.click();
        window.dispatchEvent(new Event('focus'));
        await waitUntil(() => field(el, 2).config.values.some((item: {value: string}) => item.value === 'new'));
        expect(calls).to.have.members(['flows/registry/providers_list_requested', 'flows/registry/models_list_requested']);
        expect(changes).to.be.empty;
        expect(field(el, 2).value).to.equal('nova');
        expect(qs(shadow(el), '.connection').textContent).to.include('BYOK');
        el.readOnly = true;
        await elementUpdated(el);
        expect(shadow(el).querySelector('provider-settings-link')).to.equal(null);
    });

    it('keeps a missing connection pinned and links to the task catalog', async () => {
        const config = { provider: 'custom:removed', model: 'test-model' };
        const el = await fixture<TestEl>(html`<flows-llm-config-editor .config=${config}></flows-llm-config-editor>`);
        await waitUntil(() => !!shadow(el).querySelector('.connection platform-icon'));
        expect(qs(shadow(el), '.connection').textContent).to.match(/Провайдера больше нет|Provider no longer listed/);
        expect(field(el, 2).disabled).to.equal(true);
        expect(field(el, 1).value).to.equal(config.provider);
        expect(field(el, 2).value).to.equal(config.model);
        const link = qs(shadow(qs(shadow(el), 'provider-settings-link')), 'a');
        expect(link.getAttribute('href')).to.equal('/ai-router/providers?capability=llm_chat');
    });

    it('ошибка загрузки оставляет enum и текущий выбор, повтор возвращает оба списка', async () => {
        const working = platformWs.request;
        let attempts = 0;
        platformWs.request = async () => {
            attempts++;
            throw new WsTransportError('Offline', 'ws_disconnected');
        };
        const config = { provider: 'linnex_llm', model: 'free', temperature: 0.25 };
        const el = await fixture<TestEl>(html`<flows-llm-config-editor .config=${config}></flows-llm-config-editor>`);
        await waitUntil(() => shadow(el).querySelector('[role="alert"]') !== null);
        expect(field(el, 2).type).to.equal('enum');
        expect(field(el, 2).value).to.equal('free');
        expect(field(el, 2).disabled).to.equal(true);
        expect(field(el, 1).disabled).to.equal(true);
        expect(attempts).to.equal(2);
        platformWs.request = working;
        qs(shadow(el), '[role="alert"] platform-button').click();
        await waitUntil(() => !field(el, 2).disabled && !field(el, 1).disabled);
        const managed = field(el, 1).config.values.find((option: {value: string}) => option.value === 'openrouter');
        expect(managed.label).to.equal('OpenRouter');
        expect(managed.badge.tone).to.equal('accent');
        expect(field(el, 2).value).to.equal('free');
        expect(field(el, 2).config.values.map((o: {value: string}) => o.value)).to.deep.equal(['', 'free', 'test-model']);
        const picker = qs(shadow(field(el, 2)), 'platform-field-enum');
        await waitUntil(() => !qs(shadow(picker), 'input').disabled);
        qs(shadow(picker), 'input').focus();
        await elementUpdated(picker);
        expect(qsa(shadow(picker), '[data-enum-value]').map(node => node.dataset.enumValue)).to.deep.equal(['', 'free', 'test-model']);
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

    for (const [provider, model, blocked, allowed] of [
        ['custom:lab', 'test-model', 'openrouter', 'custom:lab'],
        ['openrouter', 'test-model', 'custom:lab', 'openrouter'],
        ['linnex_llm', 'free', 'openrouter', 'linnex_llm'],
    ]) {
        it(`blocks incompatible fallback providers for ${provider} without discarding the draft`, async () => {
            const config = { provider, model, fallback_models: [{ provider: blocked, model: 'test-model' }] };
            const el = await fixture<TestEl>(html`<flows-llm-config-editor .config=${config}></flows-llm-config-editor>`);
            const child = qs<TestEl>(shadow(el), 'flows-llm-config-editor');
            await waitUntil(() => !field(child, 1).disabled && !!shadow(child).querySelector('.connection platform-icon'));
            const choices = field(child, 1).config.values;
            expect(field(child, 1).config.disabledActions.has(blocked)).to.equal(false);
            expect(choices.find((item: {value: string}) => item.value === blocked).disabledReason).to.be.ok;
            expect(choices.find((item: {value: string}) => item.value === allowed).disabledReason).to.be.undefined;
            expect(field(child, 2).disabled).to.equal(true);
            expect(field(child, 2).value).to.equal('test-model');
            const changes: unknown[] = [];
            el.addEventListener('change', e => changes.push((e as CustomEvent).detail.config));
            field(child, 2).dispatchEvent(new CustomEvent('change', { detail: { value: 'test-model' } }));
            expect(changes).to.be.empty;
            field(child, 1).dispatchEvent(new CustomEvent('change', { detail: { value: allowed } }));
            expect(changes).to.deep.equal([{ ...config, fallback_models: [{ provider: allowed }] }]);
        });
    }

    it('предлагает резерв только для совместимых задач и позволяет убрать прежний список', async () => {
        const el = await fixture<TestEl>(html`<flows-llm-config-editor></flows-llm-config-editor>`);
        expect(shadow(el).querySelector('.fallbacks-head platform-button')).to.exist;
        el.capability = 'image_gen';
        await elementUpdated(el);
        expect(shadow(el).querySelector('.fallbacks')).to.equal(null);
        el.config = { fallback_models: [{ provider: 'openai', model: 'saved' }] };
        await elementUpdated(el);
        expect(shadow(el).querySelector('.fallbacks [role="alert"]')).to.exist;
        expect(shadow(el).querySelector('.fallbacks-head platform-button')).to.equal(null);
        expect(shadow(el).querySelector('.fallbacks-list platform-button')).to.exist;
    });

    it('выбирает провайдера и модель из каталога, сохраняя остальные поля', async () => {
        const el = await fixture<TestEl>(html`
            <flows-llm-config-editor .config=${{ provider: 'linnex_llm', temperature: 0.25 }}></flows-llm-config-editor>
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
        await pick(2, 'free');
        expect(el.config).to.deep.equal({ provider: 'linnex_llm', model: 'free', temperature: 0.25 });
        await pick(1, 'openrouter');
        expect(el.config).to.deep.equal({ provider: 'openrouter', temperature: 0.25 });
        await pick(2, 'test-model');
        expect(el.config).to.deep.equal({ provider: 'openrouter', model: 'test-model', temperature: 0.25 });
    });

    it('пустой каталог блокирует выбор модели и оставляет провайдера доступным', async () => {
        platformWs.request = async opts => ({ items: opts.type === modelsListOp.commandType ? [] : [{ value: 'openrouter', label: 'OpenRouter' }] });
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

    it('keeps credentials out of the editor and opens the exact BYOK connection', async () => {
        const el = await fixture<TestEl>(html`
            <flows-llm-config-editor .config=${{ provider: 'custom:lab', model: 'test-model' }}></flows-llm-config-editor>
        `);
        await waitUntil(() => shadow(el).querySelector('.connection')?.textContent?.includes('BYOK') === true);
        const link = qs(shadow(qs(shadow(el), 'provider-settings-link')), 'a');
        expect(link.getAttribute('href')).to.equal('/ai-router/providers?provider=lab');
        expect(shadow(el).querySelector('platform-field[input-type="password"]')).to.be.null;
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
