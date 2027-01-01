import { emulateMedia, executeServerCommand, setViewport, sendKeys } from '@web/test-runner-commands';
import type { PlatformLlmConfigEditor } from '@platform/lib/components/llm/llm-config-editor.js';
import { llmContextResolveParentOp } from '@platform/lib/events/resources/flows-llm-context.resource.js';
import { flowsListOp } from '@platform/lib/events/resources/flows-flows-list.resource.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { waitUntil, fixture, fixtureCleanup, html, expect, elementUpdated, aTimeout } from '../helpers/render.js';
import { prices, signIn } from '../helpers/company-prices.js';
import billingRu from '../../../../core/i18n/translations/ru/billing.json' with { type: 'json' };
import billingEn from '../../../../core/i18n/translations/en/billing.json' with { type: 'json' };
import { shot } from '../helpers/screenshot.js';
import { ensureTokensLoaded, qs, shadow, settleAnimations, type TestEl } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import '@platform/lib/components/platform-modal-stack.js';
import platformRu from '../../../../core/i18n/translations/ru/platform.json' with { type: 'json' };
import platformEn from '../../../../core/i18n/translations/en/platform.json' with { type: 'json' };
import formRu from '../../../../core/i18n/translations/ru/form_modal.json' with { type: 'json' };
import formEn from '../../../../core/i18n/translations/en/form_modal.json' with { type: 'json' };
import ru from '../../../../core/i18n/translations/ru/frontend.json' with { type: 'json' };
import en from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { apiKeysResource, routerActivityOp, routerKeyPauseOp, routerKeyRotationOp, routerKeyHistoryOp, routerKeyArchiveOp, routerCatalogResource, routerProjectsResource, updateRouterLimitsOp } from '../../../../apps/frontend/ui/events/resources/api-keys.resource.js';
import '../../../../apps/frontend/ui/pages/api-keys/api-keys-page.js';

import {
    aiProvidersLoadOp, aiConnectionChangeOp, providerBalancesLoadOp, aiProviderNetworkPutOp, aiProviderCapabilityPutOp, aiProviderCapabilityDeleteOp,
    aiProviderLlmContextPutOp, aiProviderLlmContextDeleteOp, aiCustomProviderDeleteOp,
} from '../../../../apps/frontend/ui/events/resources/settings.resource.js';
import '../../../../apps/frontend/ui/components/company-ai-providers.js';

const original = platformWs.request;
const byokTerms = { project_check: 'within_limit', maximum_token_rub: null, maximum_usd: null };
const managedTerms = { project_check: 'within_limit', maximum_token_rub: '1', maximum_usd: null };
const usdTerms = { project_check: 'pending_rate', maximum_token_rub: null, maximum_usd: '0.05' };

describe('Router application grants', function () {
    this.timeout(20_000);

    let bodyStyles: string;
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        bootstrapTestBus({ factories: [llmContextResolveParentOp, flowsListOp, apiKeysResource, routerActivityOp, routerKeyPauseOp, routerKeyRotationOp, routerKeyHistoryOp, routerKeyArchiveOp, routerCatalogResource, routerProjectsResource, updateRouterLimitsOp,
            aiProvidersLoadOp, aiConnectionChangeOp, providerBalancesLoadOp, aiProviderNetworkPutOp, aiProviderCapabilityPutOp, aiProviderCapabilityDeleteOp,
            aiProviderLlmContextPutOp, aiProviderLlmContextDeleteOp, aiCustomProviderDeleteOp] });
        await ensureTokensLoaded();
        bodyStyles = document.body.style.cssText;
        document.body.style.minHeight = '100vh';
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        document.body.style.cssText = bodyStyles;
        platformWs.request = original;
        delete document.documentElement.dataset.theme;
        document.documentElement.style.removeProperty('font-size');
        fixtureCleanup();
        resetPlatformState();
    });

    it('keeps project usage and actions out of a member session', async () => {
        const calls: string[] = [];
        getPlatformBus().dispatch(CoreEvents.AUTH_LOGIN_SUCCEEDED, {
            user: { user_id: 'member', company_id: 'company', canAdmin: false },
        }, { source: 'local' });
        platformWs.request = opts => {
            calls.push(opts.type);
            return Promise.resolve({ items: [], total: 0 });
        };
        const page = await fixture<TestEl>(html`<frontend-api-keys-page section="ai-router-keys"></frontend-api-keys-page>`);
        await elementUpdated(page);
        expect(shadow(page).querySelector('platform-empty-state[icon=lock]')).not.to.equal(null);
        expect(shadow(page).querySelector('[data-mode]')).to.equal(null);
        expect(calls).not.to.include('frontend/api_keys/list_requested');
        expect(calls).not.to.include('frontend/router_project_limits/list_requested');
        expect(calls).not.to.include('frontend/router_project_models/list_requested');
        const providers = await fixture<TestEl>(html`<company-ai-providers router-page style="min-height: 100vh"></company-ai-providers>`);
        await elementUpdated(providers);
        expect(shadow(providers).querySelector('.custom-provider-list')).to.equal(null);
        expect(shadow(providers).querySelector('provider-network')).to.equal(null);
        expect(calls).not.to.include('frontend/ai_providers/snapshot_requested');
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
            pathname: '/ai-router/providers', routeKey: 'ai-router-providers', search: '?capability=llm_chat&extra=discard',
        }, { source: 'system' });
        await elementUpdated(providers);
        const copies: unknown[] = [];
        bus.subscribeAny(event => {
            if (event.type === CoreEvents.UI_CLIPBOARD_COPY_REQUESTED) copies.push(event.payload);
        });
        qs(shadow(providers), 'platform-empty-state platform-button').click();
        expect(copies).to.have.length(1);
        expect(copies[0]).to.include({ text: location.origin + '/ai-router/providers?capability=llm_chat' });
        expect(calls).not.to.include('frontend/ai_providers/snapshot_requested');
        expect(calls).not.to.include('frontend/router_project_activity/load_requested');
    });

    it('restricts one-time disclosure to the issuing view, including late replies', async () => {
        const bus = getPlatformBus();
        const state = () => apiKeysResource.selectors.slice(bus.getState());
        const item = {
            key_id: 'sample', name: 'Helper', paused: false, revision: 0, key_prefix: 'prefix', scopes: ['rag:read'],
            created_at: '2026-12-21T08:00:00Z', last_used: null, secret: 'once',
        };
        platformWs.request = () => Promise.resolve(item);
        const navigate = { routeKey: 'ai-router-projects', pathname: '/ai-router/projects', params: {} };
        const create = () => bus.dispatch(apiKeysResource.events.CREATE_REQUESTED, { name: item.name, scopes: item.scopes }, { source: 'local' });
        for (const [event, payload] of [
            [CoreEvents.ROUTER_ROUTE_CHANGED, navigate],
            [CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'other' }],
            [apiKeysResource.events.LIST_FAILED, { message: 'Denied', error_code: 'forbidden' }],
            [CoreEvents.AUTH_LOGGED_OUT, {}],
        ] as const) {
            create();
            await waitUntil(() => state().lastSecret?.secret === 'once');
            bus.dispatch(event, payload, { source: 'system' });
            expect(state().lastSecret, event).to.equal(null);
        }
        // Leave synchronously before the transport promise can resolve.
        create();
        expect(state().createInFlight).to.equal(true);
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, navigate, { source: 'system' });
        await waitUntil(() => !state().createInFlight);
        expect(state().lastSecret).to.equal(null);
        expect(state().items[0]).not.to.have.property('secret');

        platformWs.request = () => Promise.resolve({ ...item, revision: 1, secret: 'replacement' });
        const rotate = () => bus.dispatch(routerKeyRotationOp.events.REQUESTED,
            { key_id: item.key_id, revision: 0, mode: 'hour' }, { source: 'local' });
        const settled = () => !routerKeyRotationOp.selectors.slice(bus.getState()).busy;
        rotate();
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, navigate, { source: 'system' });
        await waitUntil(settled);
        expect(state().lastSecret).to.equal(null);
        expect(state().byId.sample?.revision).to.equal(1);
        rotate();
        bus.dispatch(apiKeysResource.events.LIST_LOADED, { items: [], total: 0 }, { source: 'ws' });
        await waitUntil(settled);
        expect(state().lastSecret).to.equal(null);
        expect(state().items).to.have.length(0);
    });

    it('keeps exact permissions through catalog errors, search and keyboard navigation', async () => {
        await setViewport({ width: 320, height: 844 });
        const bus = getPlatformBus();
        const model = 'team/' + 'a'.repeat(240);
        const offer = { ...byokTerms, offer_id: 'e'.repeat(64), method: 'responses', provider: 'custom:team', provider_label: 'Team West' };
        const offers = Object.fromEntries(Array.from({ length: 24 }, (_, i) => ['team/' + i, [{ ...offer, offer_id: i.toString(16).padStart(64, '0') }]]));
        const budget = {
            project_id: 'support', revision: 0, updated_by: null, updated_at: null, byok_daily_requests: null, byok_admissions: 0, byok_remaining: null,
            managed_daily_limit_rub: null, managed: {
                charged_rub: '0', held_rub: '0', remaining_rub: null, resets_at: '2026-12-22T00:00:00Z',
            },
        };
        const project = { project_id: 'support', budget, byok: { ...offers, [model]: [offer] }, managed: {} };
        let reads = 0;
        platformWs.request = opts => {
            if (opts.type !== 'frontend/router_project_models/list_requested') throw new Error('Unexpected key creation');
            if (!reads++) return Promise.reject(new WsTransportError('Offline'));
            return Promise.resolve({ items: [project], total: 1 });
        };
        const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'frontend.api_key_create', props: {
            preset: 'byok', route: { project: 'support', model, method: 'responses', offer_id: offer.offer_id },
        } });
        await elementUpdated(stack);
        const el = qs(document, 'frontend-create-api-key-modal');
        const root = shadow(el);
        await waitUntil(() => Boolean(root.querySelector('[role=alert] platform-button')));
        expect(reads).to.equal(1);
        qs(root, 'platform-field').dispatchEvent(new CustomEvent('change', { detail: { value: 'Support' } }));
        await elementUpdated(el);
        expect(el.validateForm()).to.have.property('grants');
        qs(root, '[role=alert] platform-button').click();
        await waitUntil(() => root.querySelectorAll('.grant').length === 20);
        expect(el.validateForm()).to.deep.equal({});
        qs(root, '.offers platform-button').click();
        await elementUpdated(el);
        expect(root.querySelectorAll('.grant')).to.have.length(25);
        const list = qs(root, '.offers');
        expect(list.scrollWidth).to.be.at.most(list.clientWidth + 1);
        const search = qs(root, '[data-field=grant-search]');
        search.dispatchEvent(new CustomEvent('change', { detail: { value: 'West team/19 responses' } }));
        await elementUpdated(el);
        expect(root.querySelectorAll('.grant')).to.have.length(1);
        const row = qs(root, '.grant');
        row.focus();
        await sendKeys({ press: 'Space' });
        await elementUpdated(el);
        expect(el._grants).to.deep.equal({ [model]: ['responses'], 'team/19': ['responses'] });
        qs(root, '[data-selected-only]').click();
        await elementUpdated(el);
        expect(root.querySelectorAll('.grant')).to.have.length(2);
        bus.dispatch(routerCatalogResource.events.LIST_LOADED, {
            items: [{ ...project, byok: offers }], total: 1,
        }, { source: 'system' });
        await elementUpdated(el);
        expect(el.formErrors).to.have.property('grants');
        await el._performSave();
        expect(el._grants[model]).to.deep.equal(['responses']);
        bus.dispatch(routerCatalogResource.events.LIST_LOADED, {
            items: [{ ...project, byok: { ...offers, [model]: [{ ...offer, offer_id: 'f'.repeat(64) }] } }], total: 1,
        }, { source: 'system' });
        await elementUpdated(el);
        expect(el.validateForm()).to.have.property('grants');
        expect(qs(root, '[data-state=offers-changed]').textContent).to.include(model);
        qs(root, '[data-state=offers-changed] platform-button').click();
        await elementUpdated(el);
        expect(el._grants).to.deep.equal({ 'team/19': ['responses'] });
        expect(el.validateForm()).to.deep.equal({});
        qs(root, '.access header platform-button').click();
        await elementUpdated(el);
        expect(el._grants).to.deep.equal({});
        expect(el.validateForm()).to.have.property('grants');
        expect(reads).to.equal(2);
    });

    it('selects a named flow and saves only its overrides with company model enforcement', async () => {
        const bus = getPlatformBus();
        const writes: unknown[] = [];
        platformWs.request = (opts) => {
            if (opts.type === 'frontend/ai_providers/snapshot_requested') return Promise.resolve({
                network: { system: false, providers: [] },
                catalog: {}, capabilities: [], custom_capabilities: [], custom_providers: [],
                llm_context: {
                    configured: true, config: { lock_summary_model: true, summary: { model: 'company' } },
                    resolved: { compaction: 'auto', summary: { model: 'company' }, rules: [
                        { id: 'reduce', action: 'summarize', when: [[{ metric: 'messages', value: 16 }]] },
                    ] },
                },
            });
            if (opts.type === 'flows/flows/list_requested') return Promise.resolve({
                items: [{ flow_id: 'lara', name: 'Lara' }], total: 1, limit: 500, offset: 0,
            });
            if (opts.type === 'flows/llm_context/resolve_parent_requested') {
                expect(opts.payload).to.deep.equal({ company_draft: {
                    lock_summary_model: true, summary: { model: 'company', keep_last_messages: 13 },
                } });
                return Promise.resolve({ resolved: { compaction: 'auto', summary: { model: 'company', keep_last_messages: 13 } } });
            }
            if (opts.type === 'frontend/ai_providers/llm_context_update_requested') {
                writes.push(opts.payload);
                return Promise.resolve({ success: true });
            }
            throw new Error(opts.type);
        };
        bus.dispatch(CoreEvents.AUTH_LOGIN_SUCCEEDED, {
            user: { user_id: 'admin', company_id: 'company', canAdmin: true },
        }, { source: 'local' });
        const page = await fixture<TestEl>(html`<company-ai-providers></company-ai-providers>`);
        const root = shadow(page);
        await waitUntil(() => Boolean(root.querySelector('.context-card')));
        qs(root, '.context-card .two-col platform-button').click();
        const scope = qs(root, '.context-card .two-col platform-field');
        await waitUntil(() => JSON.stringify(scope.config).includes('Lara'));
        const editor = qs(root, 'platform-llm-context-editor');
        editor.dispatchEvent(new CustomEvent('change', { detail: { config: {
            lock_summary_model: true, summary: { model: 'company', keep_last_messages: 13 },
        } } }));
        await elementUpdated(page);
        scope.dispatchEvent(new CustomEvent('change', { detail: { value: 'lara' } }));
        await waitUntil(() => editor.resolved?.summary?.keep_last_messages === 13);
        expect(writes).to.have.lengthOf(0);
        await elementUpdated(editor);
        const panel = qs(shadow(editor), 'platform-llm-compaction-editor');
        await elementUpdated(panel);
        expect(panel.locked).to.equal(true);
        qs(shadow(panel), 'platform-segmented-control').dispatchEvent(new CustomEvent('change', { detail: { value: 'off' } }));
        await elementUpdated(page);
        qs(root, '.context-actions platform-button:last-child').click();
        await waitUntil(() => writes.length === 1);
        expect(writes[0]).to.deep.equal({
            lock_summary_model: true, summary: { model: 'company', keep_last_messages: 13 }, flow_overrides: { lara: { compaction: 'off' } },
        });
    });

    it('keeps a company route closed until an administrator resolves a new platform restriction', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
            locale: 'ru', bundle: { ...bus.getState().i18n.translations.ru, platform: platformRu, frontend: ru },
        }, { source: 'system' });
        bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'frontend' }, { source: 'system' });
        document.documentElement.dataset.theme = 'light';
        await setViewport({ width: 1440, height: 900 });
        const provider = 'cloud_ru';
        const policy = { proxy_configured: true, provider, label: 'Cloud.ru', inherited: 'proxy', choices: ['proxy', 'blocked'] };
        const calls: unknown[] = [];
        platformWs.request = opts => {
            if (opts.type === 'frontend/ai_providers/snapshot_requested') return Promise.resolve({
                network: { system: false, providers: [
                    { ...policy, override: 'direct', active: 'blocked' },
                    { ...policy, provider: 'aitunnel', label: 'AITUNNEL', active: 'proxy', override: null },
                ] }, catalog: {}, capabilities: [], custom_capabilities: [], custom_providers: [],
            });
            if (opts.type !== 'frontend/ai_providers/network_update_requested' || !isPlainRecord(opts.payload)) {
                throw new Error('Unexpected request');
            }
            calls.push(opts.payload);
            return Promise.resolve({ ...policy, active: 'proxy', override: opts.payload.mode });
        };
        bus.dispatch(CoreEvents.AUTH_LOGIN_SUCCEEDED, {
            user: { user_id: 'admin', company_id: 'company', canAdmin: true },
        }, { source: 'local' });
        const page = await fixture<TestEl>(html`<company-ai-providers router-page></company-ai-providers>`);
        const root = shadow(page);
        await waitUntil(() => Boolean(root.querySelector('provider-network')));
        const ui = shadow(qs(root, 'provider-network'));
        qs(ui, 'summary').click();
        expect(qs(ui, '.notice').textContent).to.contain(ru.provider_network.conflict);
        expect(ui.querySelector('[aria-pressed=true]')).to.equal(null);
        expect(ui.querySelectorAll('.route:disabled')).to.have.length(3);
        expect(calls).to.have.length(0);
        await executeServerCommand('review-screenshot', {
            path: '/tmp/provider-policy.png', x: 0, y: 0, width: 1440, height: 900,
        });
        qs(ui, '[data-action=reset]').click();
        await waitUntil(() => !ui.querySelector('[data-action=reset]'));
        expect(qs(ui, '[data-mode=proxy]').getAttribute('aria-pressed')).to.equal('true');
        expect(calls).to.deep.equal([{ provider, expected: 'direct', mode: null }]);
        qs(ui, '[data-mode=proxy]').click();
        await waitUntil(() => Boolean(ui.querySelector('[data-action=reset]')));
        expect(calls[1]).to.deep.equal({ provider, expected: null, mode: 'proxy' });
        qs(ui, '[data-mode=proxy]').click();
        await elementUpdated(page);
        expect(calls).to.have.length(2);
    });

    for (const [width, theme] of [[1280, 'light'], [390, 'dark']] as const) {
        it(`connects a key and returns to a separate task assignment at ${width}px`, async () => {
            await setViewport({ width, height: 900 });
            const bus = getPlatformBus();
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
                locale: 'ru', bundle: { ...bus.getState().i18n.translations.ru, platform: platformRu, frontend: ru, billing: billingRu },
            }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale: 'ru', default_namespace: 'frontend' }, { source: 'system' });
            document.documentElement.dataset.theme = theme;
            const providers = ['AITUNNEL', 'BotHub', 'Caila', 'Cerebras', 'Cloud.ru', 'DeepInfra', 'OpenAI', 'OpenRouter']
                .map(label => ({ label, provider: label.toLowerCase(), active: 'direct', override: null,
                    proxy_configured: true, inherited: 'direct', choices: ['direct', 'proxy', 'blocked'] }));
            const catalog = [
                { value: 'openai', label: 'OpenAI', kind: 'platform', models: ['gpt-4.1-mini'], byok_allowed: true },
                { value: 'linnex_llm', label: 'Linnex', kind: 'virtual', byok_allowed: false,
                    models: [{value: 'free', label: 'Auto'}] },
                { value: 'inference', label: 'Linnex', kind: 'platform', byok_allowed: false, models: ['bge-m3'] },
            ];
            const tasks = ['llm_chat', 'llm_summarize', 'llm_format_markdown', 'llm_vision', 'embedding'];
            const saved: unknown[] = [];
            const assignments: unknown[] = [];
            const secret = 'fixture-credential-1234';
            const events: unknown[] = [];
            const stop = bus.subscribeType(aiConnectionChangeOp.events.REQUESTED, event => { events.push(event.payload); });
            platformWs.request = opts => {
                if (opts.type === 'frontend/ai_providers/snapshot_requested') return Promise.resolve({
                    network: { system: false, providers },
                    catalog: Object.fromEntries(tasks.map(task => [task, catalog])),
                    capabilities: tasks.map((capability, i) => ({
                        capability, provider: i ? null : 'openai', model: i ? null : 'gpt-4.1-mini',
                        configured: i === 0, cost_origin: assignments.length && !i ? 'company' : 'platform',
                        connection_ref: assignments.length && !i ? 'account-a' : null,
                        platform_default_provider: i === 4 ? 'inference' : 'linnex_llm',
                        platform_default_model: i === 4 ? 'bge-m3' : 'free',
                    })), custom_capabilities: tasks, custom_providers: [],
                    connections: saved.length ? [{
                        provider: 'openai', ref: 'account-a', version: 'v1', label: 'Sales',
                        base_url: null, key_masked: '****1234',
                    }] : [],
                });
                if (opts.type === 'frontend/provider_balances/list_requested') return Promise.resolve({ items: [] });
                if (opts.type === 'frontend/ai_providers/connection_change_requested') saved.push(opts.payload);
                else if (opts.type === 'frontend/ai_providers/capability_update_requested') assignments.push(opts.payload);
                else throw new Error('Unexpected request ' + opts.type);
                return Promise.resolve({ success: true });
            };
            bus.dispatch(CoreEvents.AUTH_LOGIN_SUCCEEDED, {
                user: { user_id: 'owner', company_id: 'company', canAdmin: true },
            }, { source: 'local' });
            const page = await fixture<TestEl>(html`<company-ai-providers style="box-sizing:border-box;padding:16px;"></company-ai-providers>`);
            const root = shadow(page);
            await waitUntil(() => !!root.querySelector('company-provider-keys'));
            const network = shadow(qs(root, 'provider-network'));
            const keys = () => shadow(qs(root, 'company-provider-keys'));
            const field = (type: string) => qs(keys(), 'platform-field' + type);
            const change = (value: string) => new CustomEvent('change', { detail: { value } });
            expect(root.querySelectorAll('.task')).to.have.length(tasks.length);
            expect(root.querySelector('platform-llm-config-editor')).to.equal(null);
            expect(qs<HTMLDetailsElement>(network, 'details').open).to.equal(false);
            expect(qs(keys(), '[data-save-key]').disabled).to.equal(true);
            await aTimeout(120);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/company-providers-${width}.png`, x: 0, y: 0, width, height: 900,
            });
            expect(page.scrollWidth).to.be.at.most(width + 1);
            field('[input-type=password]').dispatchEvent(change('discard-me'));
            qs(root, '.task summary').click();
            await elementUpdated(page);
            qs(root, '[data-connect]').click();
            await waitUntil(() => qs(root, 'company-provider-keys').provider === 'openai');
            expect(field('[input-type=password]').value).to.equal('');
            field(':first-child').dispatchEvent(change('Sales'));
            await elementUpdated(qs(root, 'company-provider-keys'));
            field('[input-type=password]').dispatchEvent(change(secret));
            await elementUpdated(qs(root, 'company-provider-keys'));
            qs(keys(), '[data-save-key]').click();
            await waitUntil(() => qs(root, '.connection-choice platform-field').value === 'account-a');
            expect(saved).to.have.length(1);
            expect(saved[0]).to.include({ company_id: 'company', label: 'Sales', provider: 'openai', api_key: secret });
            expect(events).to.have.length(1);
            expect(JSON.stringify(events)).not.to.include(secret);
            expect(JSON.stringify(aiConnectionChangeOp.selectors.lastRequest(bus.getState()))).not.to.include(secret);
            expect(keys().querySelector('[input-type=password]')).to.equal(null);
            expect(keys().textContent).to.include('****1234');
            expect(assignments).to.have.length(0);
            expect(qs(root, 'platform-llm-config-editor').costOrigin).to.equal('company');
            qs(root, '.capability-card .actions platform-button').click();
            await waitUntil(() => !!keys().querySelector('.links platform-button'));
            expect(assignments).to.deep.equal([{ capability: 'llm_chat', provider: 'openai',
                connection_ref: 'account-a', model: 'gpt-4.1-mini' }]);
            expect(keys().querySelector('[data-remove-key]')).to.equal(null);
            expect(qs(root, '.task .payer').textContent).to.include('Свой ключ');
            expect(page.scrollWidth).to.be.at.most(width + 1);
            stop();
        });
    }

    for (const [mode, width, locale, theme] of [
        ['byok', 390, 'ru', 'light'], ['managed', 1200, 'ru', 'dark'], ['managed', 320, 'en', 'dark'],
        ['byok', 360, 'en', 'dark'],
    ] as const) {
        it(`changes provider routes without editing credentials at ${width}px`, async () => {
            const bus = getPlatformBus();
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
                locale, bundle: { ...bus.getState().i18n.translations[locale], platform: locale === 'ru' ? platformRu : platformEn, frontend: locale === 'ru' ? ru : en },
            }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'frontend' }, { source: 'system' });
            document.documentElement.dataset.theme = theme;
            if (width === 320) document.documentElement.style.fontSize = '125%';
            await setViewport({ width, height: 844 });
            const system = mode === 'managed';
            const routes = ['direct', 'direct_then_proxy', 'proxy_then_direct', 'proxy', 'blocked'];
            const row = { proxy_configured: width !== 360, provider: 'aitunnel', label: 'AITUNNEL', inherited: 'direct', override: null, active: 'direct', choices: routes };
            const locked = { proxy_configured: width !== 360, provider: 'custom:team', label: 'Team', inherited: 'proxy', override: null, active: 'proxy', choices: ['proxy', 'blocked'] };
            const providers = [
                row,
                ...['BotHub', 'Caila', 'Cloud.ru', 'Yandex'].map(label => ({
                    ...row, label, provider: label === 'Cloud.ru' ? 'cloud_ru' : label.toLowerCase(),
                })),
                ...['Cerebras', 'DeepInfra', 'Groq', 'Hugging Face', 'Mistral', 'Requesty', 'SambaNova', 'Z.ai'].map(label => ({
                    ...locked, label, provider: label.toLowerCase().replace(/[. ]/g, ''),
                })),
                ...['Google', 'NVIDIA', 'OpenAI', 'OpenRouter'].map(label => ({
                    ...row, label, provider: label.toLowerCase(), inherited: 'blocked', active: 'blocked', choices: ['blocked'],
                })),
            ].sort((a, b) => a.label.localeCompare(b.label));
            providers.push(locked);
            let release = () => {};
            const pending = new Promise<void>(resolve => { release = resolve; });
            const changes: unknown[] = [];
            platformWs.request = opts => {
                if (opts.type === 'frontend/ai_providers/snapshot_requested') return Promise.resolve({
                    network: { system, providers }, catalog: {}, capabilities: [], custom_capabilities: [],
                    custom_providers: [{ id: 'team', label: 'Team', key_masked: '***', base_url: 'https://models.example.org/v1',
                        capabilities: ['llm_chat'], model_by_capability: { llm_chat: 'internal' } }],
                });
                if (opts.type !== 'frontend/ai_providers/network_update_requested' || !isPlainRecord(opts.payload)) {
                    throw new Error('Unexpected request');
                }
                changes.push(opts.payload);
                if (opts.payload.mode === 'proxy') return Promise.reject(new WsTransportError('Conflict'));
                const result = { ...row, active: opts.payload.mode ?? row.inherited, override: opts.payload.mode };
                if (width === 1200 && opts.payload.mode === 'proxy_then_direct') return pending.then(() => result);
                return Promise.resolve(result);
            };
            bus.dispatch(CoreEvents.AUTH_LOGIN_SUCCEEDED, {
                user: { user_id: 'admin', company_id: system ? 'system' : 'company', canAdmin: true },
            }, { source: 'local' });
            const page = await fixture<TestEl>(html`<company-ai-providers router-page></company-ai-providers>`);
            const root = shadow(page);
            await waitUntil(() => Boolean(root.querySelector('provider-network')));
            const navigate = async (search: string) => {
                bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
                    pathname: '/ai-router/providers', routeKey: 'ai-router-providers', search,
                }, { source: 'system' });
                await elementUpdated(page);
            };
            let panel = qs(root, 'provider-network');
            let ui = shadow(panel);
            expect(qs<HTMLDetailsElement>(ui, 'details').open).to.equal(false);
            qs(ui, 'summary').click();
            const option = (route: string) => qs<HTMLButtonElement>(ui, '[data-mode="' + route + '"]');
            expect(option('direct').getAttribute('aria-pressed')).to.equal('true');
            option('proxy_then_direct').click();
            if (width === 1200) {
                await waitUntil(() => option('proxy_then_direct').hasAttribute('data-pending'));
                expect(option('direct').getAttribute('aria-pressed')).to.equal('true');
                option('proxy_then_direct').click();
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/provider-pending.png', x: 0, y: 0, width, height: 844,
                });
                await navigate('?provider=team');
                const detail = shadow(qs(root, 'provider-network'));
                expect(detail.querySelector('[aria-busy=true]')).not.to.equal(null);
                expect(qs(detail, '[data-mode=proxy]').getAttribute('aria-pressed')).to.equal('true');
                release();
                await waitUntil(() => !detail.querySelector('[aria-busy=true]'));
                expect(qs(detail, '[data-mode=proxy]').getAttribute('aria-pressed')).to.equal('true');
                await navigate('');
                panel = qs(root, 'provider-network');
                ui = shadow(panel);
                qs(ui, 'summary').click();
            }
            await waitUntil(() => option('proxy_then_direct').getAttribute('aria-pressed') === 'true');
            expect(changes).to.deep.equal([{ provider: 'aitunnel', expected: null, mode: 'proxy_then_direct' }]);
            await aTimeout(150);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/provider-network-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            expect(panel.scrollWidth).to.be.at.most(width + 1);
            expect(Boolean(ui.querySelector('.notice[role=alert]'))).to.equal(width === 360);
            qs(ui, '[data-action=reset]').click();
            await waitUntil(() => option('direct').getAttribute('aria-pressed') === 'true');
            expect(changes[1]).to.deep.equal({ provider: 'aitunnel', expected: 'proxy_then_direct', mode: null });
            option('proxy').click();
            await waitUntil(() => Boolean(ui.querySelector('[role=alert]')));
            expect(option('direct').getAttribute('aria-pressed')).to.equal('true');
            if (width === 390) await executeServerCommand('review-screenshot', {
                path: '/tmp/provider-conflict.png', x: 0, y: 0, width, height: 844,
            });
            if (width === 390) {
                const editor = qs(root, 'platform-llm-context-editor');
                const draft = { profile: 'balanced' };
                editor.dispatchEvent(new CustomEvent('change', { detail: { config: draft } }));
                await elementUpdated(page);
                qs(ui, '[role=alert] button').click();
                await waitUntil(() => !ui.querySelector('[role=alert]'));
                expect(qs(root, 'platform-llm-context-editor').config).to.deep.equal(draft);
                expect(option('direct').getAttribute('aria-pressed')).to.equal('true');
            }
            qs(ui, '[data-action=block]').click();
            const confirm = qs(document, 'platform-confirm-modal');
            await elementUpdated(confirm);
            qs(shadow(confirm), 'button.btn-secondary').click();
            expect(changes).to.have.length(3);
            await elementUpdated(confirm);
            qs(ui, '[data-action=block]').click();
            const block = qs(document, 'platform-confirm-modal');
            await elementUpdated(block);
            if (width === 390) {
                await aTimeout(250);
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/provider-confirm.png', x: 0, y: 0, width, height: 844,
                });
            }
            qs(shadow(block), 'button.btn-danger').click();
            await waitUntil(() => !ui.querySelector('[data-action=block]'));
            expect(changes[3]).to.deep.equal({ provider: 'aitunnel', expected: null, mode: 'blocked' });
            expect(ui.querySelector('[aria-pressed=true]')).to.equal(null);
            if (width === 390) await executeServerCommand('review-screenshot', {
                path: '/tmp/provider-blocked.png', x: 0, y: 0, width, height: 844,
            });
            option('direct_then_proxy').click();
            await waitUntil(() => option('direct_then_proxy').getAttribute('aria-pressed') === 'true');
            expect(changes[4]).to.deep.equal({ provider: 'aitunnel', expected: 'blocked', mode: 'direct_then_proxy' });
            if (width === 360) {
                expect(qs(ui, '.notice').textContent).to.contain(en.provider_network.no_backup);
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/provider-no-backup.png', x: 0, y: 0, width, height: 844,
                });
            }
            const field = qs(ui, 'platform-field[type=enum]');
            if (width === 390) {
                const picker = shadow(qs(shadow(field), 'platform-field-enum'));
                const combo = qs<HTMLInputElement>(picker, '[role=combobox]');
                combo.focus();
                await waitUntil(() => combo.getAttribute('aria-expanded') === 'true');
                await aTimeout(200);
                expect(picker.querySelectorAll('[data-enum-value]')).to.have.length(providers.length);
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/provider-picker.png', x: 0, y: 0, width, height: 844,
                });
                await sendKeys({ type: 'team' });
                await sendKeys({ press: 'ArrowDown' });
                await sendKeys({ press: 'Enter' });
                await waitUntil(() => option('proxy').getAttribute('aria-pressed') === 'true');
            } else {
                field.dispatchEvent(new CustomEvent('change', { detail: { value: 'custom:team' } }));
            }
            await elementUpdated(panel);
            expect(option('direct').disabled).to.equal(true);
            option('direct').click();
            expect(changes).to.have.length(5);
            field.dispatchEvent(new CustomEvent('change', { detail: { value: 'aitunnel' } }));
            await elementUpdated(panel);
            expect(option('direct_then_proxy').getAttribute('aria-pressed')).to.equal('true');
            if (width === 1200) {
                expect(ui.querySelectorAll('.entry')).to.have.length(providers.length);
                const list = qs(ui, '.results');
                expect(list.clientHeight).to.be.greaterThan(180);
                expect(list.scrollHeight).to.be.greaterThan(list.clientHeight);
                expect(qs(ui, '.workspace').clientHeight).to.be.at.most(qs(ui, '.editor').scrollHeight + 1);
                const search = qs(ui, 'platform-field[type=string]');
                const input = qs<HTMLInputElement>(shadow(qs(shadow(search), 'platform-field-string')), 'input');
                input.focus();
                await sendKeys({ type: 'goog' });
                await waitUntil(() => ui.querySelectorAll('.entry').length === 1);
                await sendKeys({ press: 'ArrowDown' });
                expect(ui.activeElement).to.equal(qs(ui, '[data-provider=google]'));
                await sendKeys({ press: 'Enter' });
                await waitUntil(() => ui.querySelectorAll('.route:disabled').length === 4);
                expect(ui.querySelector('.actions button')).to.equal(null);
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/provider-restricted.png', x: 0, y: 0, width, height: 844,
                });
                input.focus();
                await sendKeys({ type: 'xyz' });
                await waitUntil(() => Boolean(ui.querySelector('.empty')));
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/provider-empty.png', x: 0, y: 0, width, height: 844,
                });
                qs(ui, '.empty button').click();
                await waitUntil(() => ui.querySelectorAll('.entry').length === providers.length);
                input.focus();
                await sendKeys({ type: 'cloud_ru' });
                await waitUntil(() => ui.querySelectorAll('.entry').length === 1);
                await sendKeys({ press: 'Enter' });
                await waitUntil(() => qs(ui, 'h4').textContent === 'Cloud.ru');
                await setViewport({ width: 768, height: 960 });
                await waitUntil(() => field.clientWidth > 0);
                expect(panel.scrollWidth).to.be.at.most(768);
                await executeServerCommand('review-screenshot', {
                    path: '/tmp/provider-tablet.png', x: 0, y: 0, width: 768, height: 960,
                });
                await setViewport({ width, height: 844 });
                expect(changes).to.have.length(5);
            }
            await navigate('?provider=team');
            const custom = shadow(qs(root, 'provider-network'));
            expect(qs<HTMLButtonElement>(custom, '[data-mode=direct]').disabled).to.equal(true);
            expect(custom.querySelector('platform-field')).to.equal(null);
            expect(qs(custom, '[data-mode=proxy]').getAttribute('aria-pressed')).to.equal('true');
            if (locale === 'ru') {
                await aTimeout(150);
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/provider-locked-${width}.png`, x: 0, y: 0, width, height: 844,
                });
            }
        });

        it(`shows provider models and recovers from an unavailable snapshot at ${width}px`, async () => {
            const bus = getPlatformBus();
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
                locale, bundle: { ...bus.getState().i18n.translations[locale], platform: locale === 'ru' ? platformRu : platformEn, frontend: locale === 'ru' ? ru : en },
            }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'frontend' }, { source: 'system' });
            document.documentElement.dataset.theme = theme;
            if (width === 320) document.documentElement.style.fontSize = '125%';
            await setViewport({ width, height: 844 });
            const calls: string[] = [];
            platformWs.request = opts => {
                calls.push(opts.type);
                if (calls.length === 1) return Promise.reject(new WsTransportError('Offline'));
                return Promise.resolve({
                    network: { system: true, providers: ['custom:support', 'openai', 'openrouter'].map((provider, i) => ({
                        provider, label: ['Support', 'OpenAI', 'OpenRouter'][i], active: 'direct', override: null,
                        proxy_configured: true, inherited: 'direct', choices: ['direct', 'blocked'],
                    })) },
                    connections: ['openai', 'openrouter'].map(provider => ({
                        ref: provider + '-key', provider, version: 'v1', label: 'Main', base_url: null, key_masked: '***42',
                    })),
                    catalog: { llm_chat: [{ value: 'openai', label: 'OpenAI', kind: 'platform',
                        models: [{ value: 'old', label: 'Archive', unavailable_reason: 'disabled' }, 'current'] },
                        { value: 'openrouter', label: 'OpenRouter', kind: 'platform', models: ['vendor/chat'] },
                        { value: 'linnex_llm', label: 'Free', kind: 'virtual', unavailable_reason: 'no_models',
                            models: [{ value: 'auto', label: 'Auto', unavailable_reason: 'no_models' }] },
                        { value: 'custom:support', label: 'Support', kind: 'custom', models: ['internal'] }] },
                    custom_capabilities: ['llm_chat'],
                    capabilities: [{ capability: 'llm_chat', configured: true, cost_origin: 'company', key_masked: '***42', provider: 'openai', connection_ref: 'openai-key' }],
                    custom_providers: [{
                        label: 'Support', id: 'support', key_masked: '***42', base_url: 'https://models.example.org/v1',
                        capabilities: ['llm_chat'], model_by_capability: { llm_chat: 'support/' + 'instruct'.repeat(8) },
                    }],
                });
            };
            bus.dispatch(CoreEvents.AUTH_LOGIN_SUCCEEDED, {
                user: { user_id: 'owner', company_id: 'company', canAdmin: true },
            }, { source: 'local' });
            const page = await fixture<TestEl>(html`<company-ai-providers router-page></company-ai-providers>`);
            const root = shadow(page);
            await waitUntil(() => Boolean(root.querySelector('[role=alert]')));
            qs(root, 'platform-button').click();
            await waitUntil(() => Boolean(root.querySelector('.task summary')));
            expect(root.querySelector('.capability-card')).to.equal(null);
            qs(root, '.task summary').click();
            qs(shadow(qs(root, 'provider-network')), '[data-provider="custom:support"]').click();
            await elementUpdated(page);
            expect(qs(root, 'dd').textContent).to.include('support/instruct');
            const catalogEditor = qs<PlatformLlmConfigEditor>(root, 'platform-llm-config-editor');
            expect(catalogEditor.costOrigin).to.equal('company');
            const virtual = catalogEditor._providerEnumConfig().values.at(-1);
            expect(virtual?.value).to.equal('linnex_llm');
            expect(virtual?.disabledReason).to.be.ok;
            expect(catalogEditor._modelOptionsForProvider('linnex_llm')[0]?.disabledReason).to.equal(virtual?.disabledReason);
            const options = catalogEditor._modelOptionsForProvider('openai');
            expect(options.map(item => item.value)).to.deep.equal(['current', 'old']);
            const ownKey = locale === 'ru' ? 'Свой ключ' : 'Own key';
            const metered = locale === 'ru' ? 'По тарифу' : 'Metered';
            expect(options[0]?.badge?.label).to.equal(ownKey);
            expect(catalogEditor._modelOptionsForProvider('openrouter')[0]?.badge?.label).to.equal(metered);
            expect(catalogEditor._modelOptionsForProvider('custom:support')[0]?.badge?.label).to.equal(ownKey);
            expect(options[1]?.disabledReason).to.equal(locale === 'ru' ? 'Модель отключена' : 'Model disabled');
            expect(calls).to.deep.equal(Array(2).fill('frontend/ai_providers/snapshot_requested'));
            await aTimeout(250);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-providers-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            expect(page.scrollWidth).to.be.at.most(width + 1);
            qs(root, '.custom-provider-card platform-button[variant=danger]').click();
            const confirm = qs(document, 'platform-confirm-modal');
            await elementUpdated(confirm);
            expect(shadow(confirm).textContent).to.include('Support');
            qs(shadow(confirm), 'button.btn-secondary').click();
            await elementUpdated(confirm);
            const link = qs(root, '.title-line a');
            expect(link.getAttribute('href')).to.equal('/ai-router/providers?provider=support');
            for (const task of ['llm_chat', 'unknown']) {
                bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
                    pathname: '/ai-router/providers', routeKey: 'ai-router-providers', search: '?capability=' + task,
                }, { source: 'system' });
                await elementUpdated(page);
                expect(root.querySelector('.custom-provider-card')).to.equal(null);
                expect(root.querySelectorAll('.capability-card')).to.have.length(task === 'llm_chat' ? 1 : 0);
                expect(root.querySelector('[role=status]') !== null).to.equal(task === 'unknown');
                expect(root.querySelector('.focused-task platform-button[icon=plus]') !== null).to.equal(task === 'llm_chat');
                if (task === 'llm_chat') {
                    await aTimeout(120);
                    await executeServerCommand('review-screenshot', {
                        path: `/tmp/lr8-task-${width}.png`, x: 0, y: 0, width, height: 844,
                    });
                    expect(page.scrollWidth).to.be.at.most(width + 1);
                }
            }
            expect(calls).to.have.length(2);
            for (const builtin of ['openrouter', 'invalid', 'custom:support', 'openai']) {
                bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
                    pathname: '/ai-router/providers', routeKey: 'ai-router-providers',
                    search: '?capability=llm_chat&builtin=' + encodeURIComponent(builtin),
                }, { source: 'local' });
                await elementUpdated(page);
                const editor = root.querySelector<PlatformLlmConfigEditor>('platform-llm-config-editor');
                if (builtin === 'openrouter' || builtin === 'openai') {
                    if (!editor) throw new Error('Expected focused provider editor');
                    await elementUpdated(editor);
                    expect(editor.providerFixed).to.equal(true);
                    expect(editor.config.provider).to.equal(builtin);
                    if (builtin === 'openrouter') {
                        expect(editor.config).to.deep.equal({ provider: builtin, model: '', connection_ref: '' });
                        expect(shadow(editor).querySelector('platform-field[input-type=password]')).to.equal(null);
                        expect(editor.clearable).to.equal(false);
                        await executeServerCommand('review-screenshot', {
                            path: `/tmp/lr9-builtin-${width}.png`, x: 0, y: 0, width, height: 844,
                        });
                        expect(page.scrollWidth).to.be.at.most(width + 1);
                    } else expect(editor.config.connection_ref).to.equal('openai-key');
                } else {
                    expect(editor).to.equal(null);
                    expect(root.querySelector('[role=status]')).to.exist;
                }
            }
            expect(calls).to.have.length(2);
            for (const search of [
                '?provider=support&capability=llm_chat', '?provider=support&provider=other', '?builtin=openrouter',
                '?capability=llm_chat&builtin=openrouter&builtin=openai', '?capability=llm_chat&capability=llm_vision',
            ]) {
                bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
                    pathname: '/ai-router/providers', routeKey: 'ai-router-providers', search,
                }, { source: 'system' });
                await elementUpdated(page);
                expect(root.querySelector('[role=status]')).not.to.equal(null);
                expect(root.querySelector('.capability-card, .custom-provider-card, platform-button[icon=copy]')).to.equal(null);
                expect(qs<HTMLAnchorElement>(root, 'a').pathname).to.equal('/ai-router/providers');
            }
            for (const id of ['support', 'deleted']) {
                bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
                    pathname: '/ai-router/providers', routeKey: 'ai-router-providers', search: '?provider=' + id,
                }, { source: 'system' });
                await elementUpdated(page);
                expect(root.querySelector('.capability-card')).to.equal(null);
                expect(root.querySelectorAll('.custom-provider-card')).to.have.length(id === 'support' ? 1 : 0);
                expect(root.querySelector('[role=status]') !== null).to.equal(id === 'deleted');
                expect(Boolean(root.querySelector('.header platform-button[icon=copy]'))).to.equal(id === 'support');
                if (id === 'support') {
                    expect(qs(root, '.billing-mode').textContent).to.equal('BYOK');
                    const copy = qs(root, '.header platform-button[icon=copy]');
                    await elementUpdated(copy);
                    expect(qs(shadow(copy), 'button').getBoundingClientRect().height).to.be.greaterThan(0);
                    expect(page.scrollWidth).to.be.at.most(width + 1);
                    await aTimeout(190);
                    await executeServerCommand('review-screenshot', {
                        path: `/tmp/router-connection-${width}.png`, x: 0, y: 0, width, height: 844,
                    });
                }
            }
            bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {
                pathname: '/ai-router/providers', routeKey: 'ai-router-providers', search: '',
            }, { source: 'system' });
            await elementUpdated(page);
            expect(calls).to.have.length(2);
            expect(root.querySelector('.custom-provider-card')).not.to.equal(null);
            const editor = qs(root, 'platform-llm-config-editor');
            editor.config = { ...editor.config, base_url: 'https://models.example.org/v1',
                folder_id: 'test', extra_request_headers: { group: 'billing' } };
            editor._onProviderChange(new CustomEvent('change', { detail: { value: 'openrouter' } }));
            await elementUpdated(page);
            expect(editor.config.connection_ref).to.equal('');
            expect(editor.config.extra_request_headers).to.equal(null);
            expect(editor.config.base_url).to.equal(null);
            expect(editor.config.folder_id).to.equal(null);
            expect(editor.costOrigin).to.equal('platform');
            await elementUpdated(editor);
            const pricing = () => qs(shadow(editor), 'platform-price-chip');
            expect(pricing().modelRoute).to.equal('managed');
            expect(pricing().external).to.equal(false);
            expect(editor._modelOptionsForProvider('openrouter')[0]?.badge?.label).to.equal(metered);
            const choose = (value: string) => new CustomEvent('change', { detail: { value } });
            const save = qs(root, '.capability-card .actions platform-button');
            expect(save.disabled).to.equal(true);
            editor._onModelChange(choose('vendor/chat'));
            editor._addFallbackModel();
            await elementUpdated(page);
            expect(editor.config.fallback_models).to.deep.equal([{}]);
            expect(save.disabled).to.equal(true);
            editor._onFallbackProviderChange(0, choose('openai'));
            editor._onFallbackModelChange(0, choose('old'));
            editor._onFallbackModelChange(0, choose('missing'));
            await elementUpdated(page);
            expect(editor.config.fallback_models).to.deep.equal([{ provider: 'openai' }]);
            expect(save.disabled).to.equal(true);
            editor._onFallbackModelChange(0, choose('current'));
            await elementUpdated(page);
            expect(editor.config.fallback_models).to.deep.equal([{ provider: 'openai', model: 'current' }]);
            expect(save.disabled).to.equal(false);
            editor._onFallbackProviderChange(0, choose('custom:support'));
            expect(editor.config.fallback_models).to.deep.equal([{ provider: 'openai', model: 'current' }]);
            qs(editor, '.connection-choice platform-field').dispatchEvent(choose('openrouter-key'));
            await elementUpdated(page);
            await elementUpdated(editor);
            expect(editor.costOrigin).to.equal('company');
            expect(pricing().external).to.equal(true);
            expect(editor._modelOptionsForProvider('openrouter')[0]?.badge?.label).to.equal(ownKey);
            expect(save.disabled).to.equal(true);
            expect(qs(shadow(editor), '.fallback-item [role=status]').textContent?.trim()).to.be.ok;
            editor._onFallbackProviderChange(0, choose('custom:support'));
            editor._onFallbackModelChange(0, choose('internal'));
            await elementUpdated(page);
            expect(save.disabled).to.equal(false);
            qs(editor, '.connection-choice platform-field').dispatchEvent(choose('platform'));
            await elementUpdated(page);
            expect(save.disabled).to.equal(true);
            editor._onFallbackProviderChange(0, choose('openrouter'));
            await elementUpdated(page);
            expect(editor.config.fallback_models).to.deep.equal([{ provider: 'openrouter' }]);
            expect(save.disabled).to.equal(true);
        });

        it(`issues ${mode} at ${width}px`, async () => {
            const bus = getPlatformBus();
            const previous = bus.getState().i18n.translations[locale];
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
                locale, bundle: { ...previous, form_modal: locale === 'ru' ? formRu : formEn, frontend: locale === 'ru' ? ru : en,
                    billing: locale === 'ru' ? billingRu : billingEn },
            }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'frontend' }, { source: 'system' });
            document.documentElement.dataset.theme = theme;
            if (width === 320) document.documentElement.style.fontSize = '125%';
            await setViewport({ width, height: 844 });
            const project = {
                project_id: 'support', revision: 1, byok_daily_requests: 100, byok_admissions: 31, byok_remaining: 69,
                updated_by: 'team-admin', updated_at: '2026-12-21T05:00:00Z',
                managed_daily_limit_rub: '50.00',
                managed: { charged_rub: '1.05', held_rub: '2', remaining_rub: '46.95', resets_at: '2026-12-22T00:00:00Z' },
            };
            const projects = () => Promise.resolve({ items: [project], total: 1 });
            const terms = mode === 'byok' ? byokTerms : managedTerms;
            const otherTerms = mode === 'managed' ? byokTerms : usdTerms;
            const providers = mode === 'byok' ? ['openai', 'custom:second'] : ['openai', 'second'];
            const publication = {
                publication_id: 'a'.repeat(64), version: 'lab/V3',
                profile: mode === 'managed' ? 'text_chat_v1' : locale === 'ru' ? 'function_chat_v1' : 'vision_chat_v1',
                providers, choices: [
                    ...providers.map((provider, i) => ({ choice_id: (i ? 'b' : 'c').repeat(64), provider })),
                    ...mode === 'byok' ? [
                        { choice_id: 'd'.repeat(64), provider: 'openai', connection_label: 'Sales' },
                        { choice_id: 'e'.repeat(64), provider: 'openai', connection_label: 'Support' },
                    ] : [],
                ],
            };
            const catalog = () => Promise.resolve({
                items: [{ project_id: 'support', budget: project, [mode]: {
                    'test/Chat': [
                        { ...terms, offer_id: '1'.repeat(64), method: 'chat/completions', context_length: 131072, provider: 'openai', provider_label: 'OpenAI', byok_task: mode === 'byok' ? 'llm_chat' : null },
                        { ...(mode === 'byok' ? byokTerms : usdTerms), offer_id: '2'.repeat(64), method: 'responses', provider: mode === 'byok' ? 'custom:second' : 'openrouter', provider_label: mode === 'byok' ? 'Lab West' : 'OpenRouter' },
                    ],
                    'test/Vector': [{ ...terms, offer_id: '3'.repeat(64), method: 'embeddings', provider: mode === 'byok' ? 'custom:team' : 'openai', provider_label: mode === 'byok' ? 'Team' : 'OpenAI' }],
                    'test/Version': [{ ...terms, offer_id: '8'.repeat(64), method: 'chat/completions',
                        provider: publication.providers[0], byok_task: mode === 'byok' ? 'llm_chat' : null,
                        provider_label: 'Lab', publication }],
                }, [mode === 'managed' ? 'byok' : 'managed']: {
                    'test/Canvas': [{
                        ...otherTerms, offer_id: '4'.repeat(64), method: 'images/generations', provider: mode === 'managed' ? 'custom:studio' : 'openrouter',
                        provider_label: mode === 'managed' ? 'Studio' : 'OpenRouter',
                        image_parameters: mode === 'managed' ? null : {
                            n: { type: 'range', min: 1, max: 4 },
                            resolution: { type: 'enum', values: ['1K', '2K', '4K'] },
                            aspect_ratio: { type: 'enum', values: ['1:1', '4:3', '16:9'] },
                            output_format: { type: 'enum', values: ['png', 'webp'] },
                            seed: { type: 'boolean' },
                        },
                    }, ...(mode === 'byok' ? [{
                        ...usdTerms, offer_id: '5'.repeat(64), method: 'images/edits', provider: 'openrouter', provider_label: 'OpenRouter',
                        image_parameters: {
                            image: { type: 'range', min: 1, max: 10, min_edge: 256, max_pixels: 16777216 },
                        },
                    }] : [])],
                    'test/Speech': [{ ...otherTerms, offer_id: '6'.repeat(64), method: 'audio/speech', provider: mode === 'managed' ? 'custom:audio' : 'openai', provider_label: mode === 'managed' ? 'Lab West' : 'OpenAI' }],
                } }], total: 1,
            });
            signIn('Support');
            const rates = prices('Support', '0');
            rates.rates.push({key: 'input', state: 'paid', amount: '0.002', example_quantity: 1000, example_total: '2'});
            const issuedSecret = 'lnxr_demo_' + 'example'.repeat(5) + '123';
            const requests: unknown[] = [];
            platformWs.request = opts => {
                if (opts.type === 'frontend/billing/quotes_requested') return Promise.resolve(rates);
                if (opts.type === 'frontend/router_project_models/list_requested') {
                    return catalog().then(({ items }) => ({ items: [...items, { project_id: 'other', budget: { ...project, project_id: 'other' },
                        [mode]: { 'test/Chat': [{
                            ...terms, offer_id: '7'.repeat(64), method: 'chat/completions', provider: 'openai', provider_label: 'OpenAI',
                            byok_task: mode === 'byok' ? 'llm_chat' : null,
                        }] },
                        [mode === 'byok' ? 'managed' : 'byok']: {},
                    }], total: 2 }));
                }
                if (!isPlainRecord(opts.payload)) throw new TypeError('Expected key payload');
                requests.push(opts.payload);
                if (requests.length === 1) return Promise.reject(new WsTransportError('Offline'));
                return Promise.resolve({
                    ...opts.payload, key_id: 'sample', paused: false, revision: 0, key_prefix: 'lnxr_prefix', secret: issuedSecret,
                    created_at: '2026-12-21T08:00:00Z', last_used: null,
                });
            };
            const stack = await fixture<TestEl>(html`<platform-modal-stack></platform-modal-stack>`);
            bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'frontend.api_key_create', props: {} });
            await elementUpdated(stack);
            const el = qs(document, 'frontend-create-api-key-modal');
            await elementUpdated(el);
            const root = shadow(el);
            async function change(field: string, value: unknown) {
                const selector = field === 'name' ? 'platform-field' : `[data-field="${field}"]`;
                qs(root, selector).dispatchEvent(new CustomEvent('change', { detail: { value } }));
                await elementUpdated(el);
            }
            await change('name', 'Support');
            expect(root.querySelector('platform-price-chip')).to.equal(null);
            await change('mode', 'managed');
            const pricing = () => shadow(qs(root, '.payment platform-price-chip'));
            const messages = (locale === 'ru' ? billingRu : billingEn).price.state;
            await waitUntil(() => qs(pricing(), 'button').dataset.mode === 'variable');
            expect(qs(pricing(), 'button').textContent).to.contain(messages.managed);
            expect(qs(pricing(), '.payer').textContent).to.contain('Support');
            await waitUntil(() => Boolean(root.querySelector('[data-field=project]')));
            await change('project', 'support');
            await change('limit', '20,50');
            await change('mode', mode);
            expect(qs(pricing(), 'button').textContent).to.contain(mode === 'byok' ? messages.external : messages.managed);
            expect(pricing().querySelectorAll('[data-rate=input]')).to.have.length(mode === 'byok' ? 0 : 1);
            const badge = qs(pricing(), 'button').getBoundingClientRect();
            expect(badge.top).to.be.greaterThan(0);
            expect(badge.bottom).to.be.at.most(window.innerHeight);
            expect(badge.right).to.be.at.most(width);
            expect(qs(root, '[data-field=project]').type).to.equal('enum');
            expect(qs(root, '[data-field=project]').config.values).to.deep.equal(['support', 'other']);
            await change('project', 'support');
            await waitUntil(() => root.textContent?.includes(mode === 'byok' ? '69' : '46') === true);
            expect(root.querySelector('[data-field=models]')).to.equal(null);
            await el._performSave();
            expect(requests).to.have.length(0);
            async function toggle(method: string) {
                qs(root, `[data-method="${method}"]`).click();
                await elementUpdated(el);
            }
            expect(root.querySelectorAll('[data-check=pending_rate]')).to.have.length(mode === 'managed' ? 1 : 0);
            await toggle('chat/completions');
            await change('project', 'other');
            expect(el._grants).to.deep.equal({});
            expect(el._limit).to.equal('');
            expect(root.querySelectorAll('[data-method]')).to.have.length(1);
            await change('project', 'support');
            if (mode === 'managed') await change('limit', '20,50');
            await toggle('chat/completions');
            await change('grant-search', 'vector');
            expect(root.querySelectorAll('[data-method]')).to.have.length(1);
            await toggle('embeddings');
            expect(el._grants).to.deep.equal({ 'test/Chat': ['chat/completions'], 'test/Vector': ['embeddings'] });
            await toggle('embeddings');
            await change('grant-search', '');
            await toggle('responses');
            await change('grant-search', 'V3 second');
            expect(root.querySelectorAll('.grant')).to.have.length(1);
            expect(qs(root, '[data-publication]').textContent).to.contain('lab/V3');
            const profileLabel = mode === 'byok'
                ? (locale === 'ru' ? 'вызов функций' : 'image analysis')
                : (locale === 'ru' ? 'только текстовый чат' : 'text chat only');
            expect(qs(root, '[data-publication]').textContent).to.contain(profileLabel);
            expect(root.querySelectorAll('.grant [data-recipient]')).to.have.length(2);
            expect(root.querySelector('.grant a')).to.equal(null);
            await toggle('chat/completions');
            const recipient = () => qs(root, '[data-recipient-model="test/Version"]');
            expect(recipient().value).to.equal(publication.publication_id);
            const pin = (mode === 'byok' ? 'e' : 'b').repeat(64);
            recipient().scrollIntoView({ block: 'center', behavior: 'instant' });
            await elementUpdated(recipient());
            const menu = shadow(qs(shadow(recipient()), 'platform-field-enum'));
            qs(menu, 'button').click();
            const target = `[data-enum-value="${pin}"]`;
            await waitUntil(() => !!menu.querySelector(target)?.getBoundingClientRect().width);
            await settleAnimations(qs(menu, 'platform-popover'));
            const option = qs(menu, target);
            expect(menu.querySelector('[data-enum-value=""]')).to.equal(null);
            expect(menu.querySelectorAll('[data-enum-value]')).to.have.length(publication.choices.length + 1);
            const rect = option.getBoundingClientRect();
            expect(rect.left).to.be.at.least(0);
            expect(rect.right).to.be.at.most(width + 1);
            expect(rect.bottom).to.be.at.most(845);
            expect(option.textContent).to.contain(mode === 'byok' ? 'Support' : 'second');
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-choices-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            option.click();
            await waitUntil(() => recipient().value === pin);
            await settleAnimations(qs(menu, 'platform-popover'));
            for (const value of ['unknown', '']) {
                recipient().dispatchEvent(new CustomEvent('change', { detail: { value } }));
                await elementUpdated(el);
                expect(recipient().value).to.equal(pin);
            }
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-version-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            await change('grant-search', '');
            expect(root.querySelectorAll('.grant[aria-pressed=true]')).to.have.length(3);
            qs(root, '[data-selected-only]').click();
            await elementUpdated(el);
            expect(root.querySelectorAll('[data-method]')).to.have.length(3);
            qs(root, '[data-selected-only]').click();
            await elementUpdated(el);
            expect(el.formErrors).to.deep.equal({});
            await aTimeout(300);
            const picker = qs(root, '.picker').getBoundingClientRect();
            const review = qs(root, '.review').getBoundingClientRect();
            if (width === 1200) expect(review.left).to.be.greaterThan(picker.right);
            else expect(review.top).to.be.greaterThan(picker.bottom);
            for (const row of root.querySelectorAll('.grant')) {
                const bounds = row.getBoundingClientRect();
                expect(row.scrollWidth).to.be.at.most(row.clientWidth + 1);
                for (const node of row.children) {
                    const box = node.getBoundingClientRect();
                    expect(box.top).to.be.at.least(bounds.top - 1);
                    expect(box.bottom).to.be.at.most(bounds.bottom + 1);
                }
            }
            await sendKeys({ press: 'Tab' });
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-key-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            expect(qs(root, 'form').scrollWidth).to.be.at.most(qs(root, 'form').clientWidth + 1);
            await el._performSave();
            expect(requests).to.have.length(1);
            expect(el.isDirty).to.equal(true);
            expect(bus.getState().modals.stack).to.have.length(1);
            await waitUntil(() => root.querySelectorAll('.grant[aria-pressed=true]').length === 3);
            await el._performSave();
            expect(requests).to.have.length(2);
            expect(requests[1]).to.deep.equal(requests[0]);
            expect(requests[1]).to.have.property('router_issuance_id').that.matches(/^[a-f0-9-]{36}$/);
            expect(requests[1]).to.have.deep.property('router_offers', ['1'.repeat(64), '2'.repeat(64), '8'.repeat(64)]);
            const state = apiKeysResource.selectors.slice(bus.getState());
            const record = state.items[0];
            if (!record) throw new Error('Missing created key');
            expect(record.scopes).to.deep.equal(['router:invoke']);
            expect(record.router_policy?.billing_mode).to.equal(mode);
            expect(record.router_policy?.grants).to.deep.equal({
                'test/Chat': ['chat/completions', 'responses'], 'test/Version': ['chat/completions'],
            });
            expect(record.router_policy?.publications).to.deep.equal({ 'test/Version': pin });
            expect(record.router_policy?.daily_limit_rub).to.equal(mode === 'managed' ? '20.50' : undefined);
            expect(record).not.to.have.property('secret');
            expect(state.lastSecret?.secret).to.equal(issuedSecret);
            await aTimeout(300);
            const router_budget = mode === 'managed' ? {
                charged_rub: '0.105', held_rub: '1', remaining_rub: '19.395', resets_at: '2027-01-01T00:00:00Z',
            } : null;
            const offsets: number[] = [];
            let activityRequests = 0;
            const keyRequests: unknown[] = [];
            const updates: unknown[] = [];
            let revision = 0;
            platformWs.request = opts => {
                if (opts.type === 'frontend/api_keys/archive_requested') {
                    expect(opts.payload).to.deep.equal({ limit: 20, offset: 0 });
                    return Promise.resolve({ items: [{
                        key_id: record.key_id, name: record.name, project_id: 'support', created_at: record.created_at,
                    }], total: 1, limit: 20, offset: 0 });
                }
                if (opts.type === 'frontend/api_keys/history_requested') {
                    expect(opts.payload).to.deep.equal({ key_id: record.key_id });
                    return Promise.resolve({ key_id: record.key_id, next_before: null, items: [{
                        revision, actor_id: 'operator', created_at: record.created_at, overlap_until: null,
                        action: revision === 2 ? 'resumed' : 'rotated',
                    }] });
                }
                if (opts.type === 'frontend/api_keys/rotate_requested') {
                    expect(opts.payload).to.deep.equal({ key_id: record.key_id, mode: 'hour', revision: 2 });
                    revision++;
                    return Promise.resolve({
                        ...record, revision, router_budget, secret: 'new-secret', key_prefix: 'new-prefix',
                        previous_valid_until: new Date(Date.now() + 3600000).toISOString(),
                        previous_last_used: record.created_at,
                    });
                }
                if (opts.type === 'frontend/api_keys/pause_requested') {
                    const paused = revision === 0;
                    expect(opts.payload).to.deep.equal({ key_id: record.key_id, revision, paused });
                    revision++;
                    return Promise.resolve({ ...record, router_budget, paused, revision });
                }
                if (opts.type === 'frontend/router_project_limits/list_requested') return projects();
                if (opts.type === 'frontend/router_project_models/list_requested') return catalog();
                if (opts.type === 'frontend/router_project_activity/load_requested') {
                    if (isPlainRecord(opts.payload) && opts.payload.key_id) {
                        keyRequests.push(opts.payload);
                        return Promise.resolve({ project_id: 'support', key_id: record.key_id, items: [], has_more: false });
                    }
                    activityRequests++;
                    if (activityRequests === 5) {
                        expect(opts.payload).to.deep.equal({ project_id: 'support', cursor: 'next-page' });
                        return Promise.resolve({ project_id: 'support', items: [], has_more: false });
                    }
                    if (activityRequests === 7) {
                        expect(opts.payload).to.deep.equal({
                            project_id: 'support', operation_id: '00000000-0000-0000-0000-000000000004',
                        });
                    }
                    if (activityRequests === 3) {
                        expect(opts.payload).to.deep.equal({
                            project_id: 'support', operation_id: '00000000-0000-0000-0000-000000000003',
                        });
                        return Promise.resolve({ project_id: 'support', items: [] });
                    }
                    if (activityRequests !== 7) expect(opts.payload).to.deep.equal({ project_id: 'support' });
                    const inference = activityRequests === 6;
                    if (activityRequests === 1) return Promise.reject(new WsTransportError('Offline'));
                    return Promise.resolve({ project_id: 'support', next_cursor: 'next-page', has_more: true, items: [{
                        operation_id: '00000000-0000-0000-0000-000000000001', model_id: inference ? 'test/Voice' : 'test/Chat',
                        endpoint: inference ? 'audio/speech' : 'chat/completions', created_at: '2026-12-22T08:00:00Z', billing_mode: mode,
                        model_selection: inference ? null : { version: publication.version, provider: publication.providers[1], position: 2 },
                        state: 'settled', charged_rub: mode === 'byok' ? '0' : '0.105', held_rub: '0',
                        request_id: '00000000-0000-0000-0000-000000000001', proxy_replaced: true,
                        pricing: mode === 'byok' ? null : inference ? {
                            source: 'inference', units: 3, unit_rub: '0.035',
                        } : activityRequests === 4 ? {
                            source: 'usd', cost_usd: '0.00105', multiplier: '1.25', rub_per_usd: '80', rate_date: '2026-12-21',
                        } : {
                            source: 'tokens',
                            lines: [
                                { category: 'input', tokens: 85, rate_rub: '0.00075', subtotal_rub: '0.06375' },
                                { category: 'read', tokens: 100, rate_rub: '0', subtotal_rub: '0' },
                                { category: '30m', tokens: 10, rate_rub: '0.0005', subtotal_rub: '0.005' },
                                { category: '12h', tokens: 5, rate_rub: '0.00125', subtotal_rub: '0.00625' },
                                { category: 'output', tokens: 30, rate_rub: '0.001', subtotal_rub: '0.03' },
                            ],
                            comparison: { effect: 'saving', difference_rub: '0.075', without_cache_rub: '0.18' },
                        },
                        inference_units: inference ? 3 : null, reasoning_tokens: inference ? null : 12, search_units: inference ? null : 0, reconciled: !inference,
                        ...(inference ? {
                            prompt_tokens: null, completion_tokens: null, cached_tokens: null, cache_write_tokens: null,
                            uncached_tokens: null, cache_writes: [],
                        } : {
                            prompt_tokens: 200, completion_tokens: 30, cached_tokens: 100, cache_write_tokens: 15,
                            uncached_tokens: 85, cache_writes: [{ lifetime: '30m', tokens: 10 }, { lifetime: '12h', tokens: 5 }],
                        }),
                    }, {
                        operation_id: '00000000-0000-0000-0000-000000000002', model_id: 'test/Chat',
                        endpoint: 'responses', created_at: '2026-12-22T07:00:00Z', billing_mode: mode,
                        inference_units: null, reasoning_tokens: null, search_units: null, reconciled: false,
                        state: 'reconciliation', charged_rub: null, held_rub: mode === 'byok' ? '0' : '1',
                        request_id: '00000000-0000-0000-0000-000000000004', proxy_replaced: false, pricing: null,
                        prompt_tokens: null, completion_tokens: null, cached_tokens: null, cache_write_tokens: null, uncached_tokens: null, cache_writes: [],
                    }] });
                }
                if (opts.type === 'frontend/router_project_limits/update_requested') {
                    updates.push(opts.payload);
                    project.revision++;
                    project.byok_daily_requests = 150;
                    project.byok_remaining = 119;
                    if (updates.length === 2) return Promise.resolve(project);
                    return Promise.reject(new WsTransportError('Changed', 'router_limits_changed'));
                }
                if (!isPlainRecord(opts.payload)) throw new TypeError('Expected list payload');
                const { limit, offset } = opts.payload;
                if (typeof limit !== 'number' || typeof offset !== 'number') throw new TypeError('Missing pagination');
                offsets.push(offset);
                const items = offset === 0 ? Array.from({ length: limit }, (_, index) => ({
                    key_id: 'ordinary-' + index, paused: false, revision: 0, key_prefix: 'hum_prefix', name: 'Platform',
                    created_at: record.created_at, scopes: ['rag:read'], last_used: null,
                })) : [{ ...record, router_budget }];
                return Promise.resolve({ items, total: limit + 1 });
            };
            bus.dispatch(CoreEvents.AUTH_LOGIN_SUCCEEDED, {
                user: { user_id: 'owner', company_id: 'company', canAdmin: true },
            }, { source: 'local' });
            const page = await fixture<TestEl>(html`<frontend-api-keys-page section="ai-router-keys"></frontend-api-keys-page>`);
            await elementUpdated(page);
            await waitUntil(() => apiKeysResource.selectors.slice(bus.getState()).items.length === 201);
            await elementUpdated(page);
            expect(offsets).to.deep.equal([0, 200]);
            expect(shadow(page).activeElement).to.equal(qs(shadow(page), '.secret-banner .btn-primary'));
            expect(shadow(page).querySelectorAll('tbody tr')).to.have.length(1);
            if (mode === 'managed') await waitUntil(() => shadow(page).textContent?.includes('395') === true);
            expect(shadow(page).querySelector('.info-banner')).to.equal(null);
            const keySearch = qs(shadow(page), '[data-field=key-search]');
            for (const [value, count] of [['SUPP', 1], ['lnxr_prefix', 0], ['sample', 1], ['', 1]] as const) {
                keySearch.dispatchEvent(new CustomEvent('change', { detail: { value } }));
                await elementUpdated(page);
                expect(shadow(page).querySelectorAll('tbody tr')).to.have.length(count);
            }
            const guide = qs<HTMLDetailsElement>(shadow(page), '.secret-banner .quickstart');
            const guideToggle = qs<HTMLElement>(guide, 'summary');
            const keyBox = qs(shadow(page), '.secret code').getBoundingClientRect();
            const copySecret = qs(shadow(page), '.secret .btn');
            const copyBox = copySecret.getBoundingClientRect();
            expect(copyBox.right).to.be.at.most(width);
            expect(qs(shadow(page), '.secret code').textContent).to.equal(issuedSecret);
            expect(copyBox.left - keyBox.right).to.be.at.least(8);
            if (getComputedStyle(qs(copySecret, 'span')).display === 'none') {
                expect(copyBox.height).to.be.closeTo(copyBox.width, 0.5);
                expect(getComputedStyle(copySecret).borderRadius).to.equal('9999px');
                expect(copyBox.top + copyBox.height / 2).to.be.closeTo(keyBox.top + keyBox.height / 2, 0.5);
            } else {
                expect(copyBox.height).to.be.closeTo(keyBox.height, 0.5);
            }
            expect(guideToggle.getBoundingClientRect().top - keyBox.bottom).to.be.at.least(16);
            expect(guideToggle.getBoundingClientRect().height).to.be.at.least(44);
            expect(getComputedStyle(guideToggle).listStyleType).to.equal('none');
            expect(getComputedStyle(guideToggle).backgroundColor).to.equal('rgba(0, 0, 0, 0)');
            expect(getComputedStyle(guide).borderTopWidth).to.equal('1px');
            const marker = () => getComputedStyle(guideToggle, '::after');
            const settleDisclosure = (summary: Element) => waitUntil(() =>
                summary.getAnimations({ subtree: true }).every(animation => animation.playState === 'finished'));
            const closed = marker().transform;
            expect(closed).not.to.equal('none');
            guideToggle.focus();
            await sendKeys({ press: 'Enter' });
            await waitUntil(() => guide.open);
            await settleDisclosure(guideToggle);
            expect(marker().transform).not.to.equal(closed);
            try {
                await emulateMedia({ reducedMotion: 'reduce' });
                expect(parseFloat(marker().transitionDuration)).to.equal(0);
                await sendKeys({ press: 'Space' });
                await waitUntil(() => !guide.open);
                expect(shadow(page).activeElement).to.equal(guideToggle);
                expect(marker().transform).to.equal(closed);
            } finally {
                await emulateMedia({ reducedMotion: 'no-preference' });
            }
            const banner = qs(shadow(page), '.secret-banner');
            guideToggle.blur();
            banner.scrollIntoView({ block: 'center' });
            await shot(banner, `/tmp/router-issued-${width}.png`);
            guideToggle.click();
            await settleDisclosure(guide);
            banner.scrollIntoView({ block: 'center' });
            await shot(banner, `/tmp/router-guide-${width}.png`);
            guideToggle.focus();
            await sendKeys({ press: 'Tab' });
            const client = qs(guide, 'platform-segmented-control');
            const segments = shadow(client).querySelectorAll<HTMLButtonElement>('button.segment');
            expect(segments).to.have.length(3);
            for (const [index, method] of ['/models', 'from openai import OpenAI', 'import OpenAI from'].entries()) {
                const segment = segments[index]!;
                segment.click();
                await elementUpdated(page);
                await elementUpdated(client);
                expect(segment.getAttribute('aria-pressed')).to.equal('true');
                const code = qs(guide, 'pre').textContent;
                expect(code).to.include(method).and.to.include('ROUTER_API_KEY').and.to.include('ROUTER_BASE_URL');
                expect(code).not.to.include(issuedSecret);
                expect(page.scrollWidth).to.be.at.most(width + 1);
            }
            await aTimeout(300);
            const copy = qs(shadow(qs(guide, 'platform-button')), 'button');
            expect(copy.getBoundingClientRect().width).to.be.greaterThan(0);
            guideToggle.click();
            await settleDisclosure(guideToggle);
            const details = qs(shadow(page), '.router-access details');
            const modelsToggle = qs<HTMLElement>(details, 'summary');
            modelsToggle.focus();
            modelsToggle.click();
            expect(details.textContent).to.include('test/Chat');
            await settleDisclosure(modelsToggle);
            await sendKeys({ press: 'Tab' });
            banner.scrollIntoView({ block: 'start' });
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-key-list-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            const pause = qs(shadow(page), '[data-action=pause]');
            for (const action of shadow(page).querySelectorAll('.record-actions button')) {
                expect(action.scrollWidth).to.be.at.most(action.clientWidth + 1);
                expect(action.getBoundingClientRect().height).to.be.at.most(48);
            }
            pause.focus();
            pause.click();
            await waitUntil(() => Boolean(shadow(page).querySelector('[data-action=resume]')));
            expect(shadow(page).querySelector('.paused')).to.exist;
            expect(shadow(page).activeElement).to.equal(pause);
            expect(page.scrollWidth).to.be.at.most(width + 1);
            pause.click();
            await waitUntil(() => Boolean(shadow(page).querySelector('[data-action=pause]')));
            expect(shadow(page).querySelector('.paused')).to.equal(null);
            expect(offsets).to.deep.equal([0, 200]);
            const manage = qs(shadow(page), '[data-action=manage-key]');
            manage.click();
            await waitUntil(() => shadow(page).querySelector('.key-panel .event')?.textContent?.includes('operator'));
            const keyPanel = qs(shadow(page), '.key-panel');
            keyPanel.scrollIntoView({ block: 'center' });
            await shot(keyPanel, `/tmp/router-manage-${width}.png`);
            expect(keyPanel.scrollWidth).to.be.at.most(keyPanel.clientWidth + 1);
            qs(keyPanel, '[data-action=copy-rules]').click();
            await waitUntil(() => document.querySelector('frontend-create-api-key-modal')
                ?.shadowRoot?.querySelectorAll('[data-method]').length === 3);
            const draft = qs(document, 'frontend-create-api-key-modal');
            const draftRoot = shadow(draft);
            expect(draft._grants).to.deep.equal({});
            expect(draft._mode).to.equal(mode);
            expect(draft._name).to.equal('');
            expect(draft._limit).to.equal(record.router_policy?.daily_limit_rub ?? '');
            expect(draft._expiresAt).to.equal(record.router_policy?.expires_at);
            expect(draftRoot.textContent).not.to.include(issuedSecret);
            expect(draftRoot.querySelector('[data-method=embeddings]')).to.equal(null);
            expect(draftRoot.querySelector('[data-field=days]')).to.equal(null);
            qs(draftRoot, '[data-method=responses]').click();
            await elementUpdated(draft);
            expect(draft._grants).to.deep.equal({ 'test/Chat': ['responses'] });
            expect(requests).to.have.length(2);
            draft.closeAfterSave();
            await waitUntil(() => !document.querySelector('frontend-create-api-key-modal'));
            qs(keyPanel, '[data-rotation=hour]').click();
            await elementUpdated(page);
            expect(revision).to.equal(2);
            qs(keyPanel, '[data-action=confirm-rotation]').click();
            await waitUntil(() => apiKeysResource.selectors.slice(bus.getState()).lastSecret?.secret === 'new-secret');
            await elementUpdated(page);
            expect(qs(shadow(page), '.secret code').textContent).to.equal('new-secret');
            expect(qs(keyPanel, '[data-rotation=finish]')).to.exist;
            expect(keyPanel.textContent).not.to.include('new-secret');
            expect(JSON.stringify(apiKeysResource.selectors.slice(bus.getState()).items)).not.to.include('new-secret');
            expect(routerKeyRotationOp.selectors.slice(bus.getState()).lastResult).to.equal(null);
            manage.click();
            const showRequests = qs(shadow(page), '[data-action=key-activity]');
            showRequests.click();
            await waitUntil(() => Boolean(shadow(page).querySelector('.activity [role=status]')));
            expect(qs(shadow(page), '.activity').textContent).to.include('X-Request-ID');
            const requestId = '00000000-0000-0000-0000-000000000003';
            qs(shadow(page), '[data-field=request-id]').dispatchEvent(new CustomEvent('change', { detail: { value: requestId } }));
            await elementUpdated(page);
            qs(shadow(page), '[data-action=lookup]').click();
            await waitUntil(() => keyRequests.length === 2 && !shadow(page).querySelector('.activity[aria-busy=true]'));
            expect(keyRequests).to.deep.equal([
                { project_id: 'support', key_id: record.key_id },
                { project_id: 'support', key_id: record.key_id, operation_id: requestId },
            ]);
            showRequests.click();
            await elementUpdated(page);
            expect(shadow(page).querySelector('.activity')).to.equal(null);
            const previousRequest = platformWs.request;
            platformWs.request = () => Promise.resolve({ ...record, secret: null });
            bus.dispatch(apiKeysResource.events.CREATE_REQUESTED, requests[1], { source: 'local' });
            await waitUntil(() => Boolean(shadow(page).querySelector('[data-recovered]')));
            const recovered = qs(shadow(page), '[data-recovered]');
            expect(recovered.textContent).to.include(record.key_prefix);
            expect(recovered.querySelector('code')).to.equal(null);
            expect(recovered.textContent).not.to.include(issuedSecret);
            platformWs.request = previousRequest;
            bus.dispatch(apiKeysResource.events.REMOVED, { key_id: record.key_id }, { source: 'system' });
            expect(apiKeysResource.selectors.slice(bus.getState()).lastSecret).to.equal(null);
            await elementUpdated(page);
            expect(shadow(page).querySelector('.secret-banner')).to.equal(null);
            expect(qs(shadow(page), '.mode-actions a').getAttribute('href')).to.equal('/ai-router/providers');
            qs(shadow(page), '[data-action=archive]').click();
            await waitUntil(() => Boolean(shadow(page).querySelector('[data-action=archive-history]')));
            const archive = qs(shadow(page), '.archive');
            expect(archive.textContent).to.include(record.key_id);
            expect(archive.textContent).not.to.include(issuedSecret);
            expect(archive.querySelector('[data-rotation], [data-action=copy-rules], [data-action=resume]')).to.equal(null);
            qs(archive, '[data-action=archive-history]').click();
            await waitUntil(() => Boolean(archive.querySelector('.event')));
            qs(archive, '[data-action=key-activity]').click();
            await waitUntil(() => Boolean(archive.querySelector('.activity [role=status]')));
            expect(keyRequests.at(-1)).to.deep.equal({ project_id: 'support', key_id: record.key_id });
            expect(archive.querySelector('.quickstart')).to.equal(null);
            expect(page.scrollWidth).to.be.at.most(width + 1);
            qs(shadow(page), '[data-action=archive]').click();
            await elementUpdated(page);
            expect(shadow(page).querySelector('.archive')).to.equal(null);
            async function openSection(section: string) {
                page.section = section;
                await elementUpdated(page);
                expect(shadow(page).querySelectorAll('.workspace [aria-current=page]')).to.have.length(1);
                expect(Boolean(shadow(page).querySelector('.catalog'))).to.equal(section === 'ai-router-catalog');
                expect(Boolean(shadow(page).querySelector('.projects'))).to.equal(section === 'ai-router-projects');
            }
            expect(page.scrollWidth).to.be.at.most(width + 1);
            page.scrollIntoView({ block: 'start', behavior: 'instant' });
            await openSection('ai-router');
            const heading = qs(shadow(page), '.key-modes h2');
            const headingColor = getComputedStyle(heading).color;
            const token = document.createElement('span');
            token.style.color = 'var(--text-primary)';
            shadow(page).append(token);
            expect(getComputedStyle(heading).color).to.equal(getComputedStyle(token).color);
            token.remove();
            await aTimeout(300);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-key-console-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            await openSection('ai-router-projects');
            await waitUntil(() => Boolean(shadow(page).querySelector('.projects[aria-busy=false] [data-project=support]')));
            if (width === 1200) {
                const items = Array.from({ length: 200 }, (_, i) => ({ ...project, project_id: 'app-' + i }));
                bus.dispatch(routerProjectsResource.events.LIST_LOADED, { items: [...items, project], total: 201 }, { source: 'system' });
                await elementUpdated(page);
                expect(shadow(page).querySelectorAll('[data-project]')).to.have.length(6);
                qs(shadow(page), '[data-action=more-projects]').click();
                await elementUpdated(page);
                expect(shadow(page).querySelectorAll('[data-project]')).to.have.length(12);
                const search = qs(shadow(page), '[data-field=project-search]');
                for (const value of ['missing', 'SUPP']) {
                    search.dispatchEvent(new CustomEvent('change', { detail: { value } }));
                    await elementUpdated(page);
                    expect(shadow(page).querySelectorAll('[data-project]')).to.have.length(value === 'missing' ? 0 : 1);
                }
            }
            await openSection('ai-router-catalog');
            await waitUntil(() => Boolean(shadow(page).querySelector('.catalog [data-method]')));
            if (mode === 'byok') {
                const builtin = qs(shadow(page), '.catalog a[href="/ai-router/providers?capability=llm_chat&builtin=openai"]');
                expect(builtin.textContent).to.include('OpenAI');
            }
            const quote = qs(shadow(page), '.catalog .method [data-check=pending_rate]');
            expect(quote.parentElement?.querySelector('[data-hold]')?.textContent).to.include('USD');
            const searchModels = qs(shadow(page), '[data-field=model-search]');
            qs(shadow(page), '.catalog').scrollIntoView();
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-catalog-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            expect(page.scrollWidth).to.be.at.most(width + 1);
            const shell = qs(shadow(qs(shadow(searchModels), 'platform-field-shell')), '.field-pill');
            const fieldHeight = shell.getBoundingClientRect().height;
            const shellStyle = getComputedStyle(shell);
            expect(shellStyle.borderRadius).to.equal(shellStyle.getPropertyValue('--radius-full').trim());
            const buttonRadius = shellStyle.getPropertyValue('--control-radius').trim();
            function checkControl(selector: string) {
                const button = qs(shadow(qs(shadow(page), selector)), 'button');
                expect(button.getBoundingClientRect().height, selector).to.equal(fieldHeight);
                expect(getComputedStyle(button).borderRadius, selector).to.equal(buttonRadius);
            }
            checkControl('.catalog [data-method]');
            const context = qs(shadow(page), '[data-field=model-context]');
            context.dispatchEvent(new CustomEvent('change', { detail: { value: '131072' } }));
            await elementUpdated(page);
            expect(shadow(page).querySelectorAll('.catalog article')).to.have.length(1);
            expect(qs(shadow(page), '[data-context]').textContent).to.include((131072).toLocaleString(locale));
            expect(qs(shadow(page), '.catalog [data-method]').dataset.method).to.equal('chat/completions');
            expect(shadow(page).querySelectorAll('.catalog [data-method]')).to.have.length(1);
            expect(page.scrollWidth).to.be.at.most(width + 1);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/l15-context-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            context.dispatchEvent(new CustomEvent('change', { detail: { value: '' } }));
            await elementUpdated(page);
            for (const value of ['support RAG ' + mode, 'no-match']) {
                searchModels.dispatchEvent(new CustomEvent('change', { detail: { value } }));
                await elementUpdated(page);
                expect(shadow(page).querySelectorAll('.catalog article')).to.have.length(value === 'no-match' ? 0 : 1);
            }
            qs(shadow(page), '[data-action=clear-model-search]').click();
            await elementUpdated(page);
            expect(shadow(page).querySelectorAll('.catalog article')).to.have.length(6);
            expect(qs(shadow(page), '.catalog [data-publication]').textContent).to.contain('lab/V3');
            const links = shadow(page).querySelectorAll<HTMLAnchorElement>('.catalog [data-recipient] a');
            expect(Array.from(links, link => new URL(link.href).search))
                .to.deep.equal(mode === 'byok' ? ['?capability=llm_chat&builtin=openai', '?provider=second'] : []);
            const task = qs(shadow(page), '[data-field=model-task]');
            expect(task.getBoundingClientRect().height).to.be.greaterThan(0);
            for (const [value, count] of [['image_gen', 1], ['image_edit', mode === 'byok' ? 1 : 0], ['', 6]] as const) {
                task.dispatchEvent(new CustomEvent('change', { detail: { value } }));
                await elementUpdated(page);
                expect(shadow(page).querySelectorAll('.catalog article')).to.have.length(count);
                if (value === 'image_edit' && count === 1) {
                    const details = qs<HTMLDetailsElement>(shadow(page), '.image-options');
                    if (!details.open) qs<HTMLElement>(shadow(page), '.image-options summary').click();
                    expect(details.open).to.equal(true);
                    expect(qs(details, 'dl').getBoundingClientRect().height).to.be.greaterThan(0);
                    expect(details.textContent).to.include('256 px').and.to.include('1–10');
                    expect(details.textContent).to.include((16777216).toLocaleString(locale));
                    expect(details.textContent).not.to.include('router_console.');
                    qs(shadow(page), '.catalog').scrollIntoView();
                    await executeServerCommand('review-screenshot', {
                        path: `/tmp/lr11-edits-${locale}-${width}.png`, x: 0, y: 0, width, height: 844,
                    });
                    expect(page.scrollWidth).to.be.at.most(width + 1);
                }
                if (value === 'image_edit' && count === 0) {
                    const link = qs(shadow(page), '.catalog .empty-action a');
                    expect(link.getAttribute('href')).to.equal('/ai-router/providers?capability=image_edit');
                    expect(link.textContent).not.to.include('router_console.');
                    expect(qs(shadow(page), '.catalog [role=status]').textContent).to.include(locale === 'ru' ? 'для этой задачи' : 'for this task');
                    qs(shadow(page), '.catalog').scrollIntoView();
                    await executeServerCommand('review-screenshot', {
                        path: `/tmp/router-missing-${width}.png`, x: 0, y: 0, width, height: 844,
                    });
                    expect(page.scrollWidth).to.be.at.most(width + 1);
                }
                if (value === 'image_gen') {
                    expect(qs(shadow(page), '.catalog article').textContent).to.include('test/Canvas');
                    expect(qs(shadow(page), '[data-method="images/generations"]')).to.exist;
                    const settings = shadow(page).querySelector<HTMLDetailsElement>('.image-options');
                    if (mode === 'byok') {
                        qs<HTMLElement>(shadow(page), '.image-options summary').click();
                        expect(settings?.open).to.equal(true);
                        expect(settings?.textContent).to.include('1–4').and.to.include('1K · 2K · 4K');
                        expect(settings?.textContent).not.to.include('router_console.');
                    } else {
                        expect(settings).to.equal(null);
                    }
                    qs(shadow(page), '.catalog').scrollIntoView();
                    await executeServerCommand('review-screenshot', {
                        path: `/tmp/router-images-${width}.png`, x: 0, y: 0, width, height: 844,
                    });
                    expect(page.scrollWidth).to.be.at.most(width + 1);
                }
            }
            const ref = mode === 'byok' ? 'second' : 'audio';
            const anchor = qs(shadow(page), `.catalog article a[href="/ai-router/providers?provider=${ref}"]`);
            expect(anchor.textContent).to.include('Lab West');
            expect(anchor.getAttribute('title')).to.equal('custom:' + ref);
            const payer = qs(shadow(page), '[data-field=model-mode]');
            for (const value of ['byok', 'managed', '']) {
                payer.dispatchEvent(new CustomEvent('change', { detail: { value } }));
                await elementUpdated(page);
                const cards = shadow(page).querySelectorAll('.catalog article');
                expect(cards).to.have.length(value ? value === mode ? 4 : 2 : 6);
                if (value) for (const card of cards) expect(qs(card, '.payer').getAttribute('data-mode')).to.equal(value);
            }
            searchModels.dispatchEvent(new CustomEvent('change', { detail: { value: 'lab west' } }));
            await elementUpdated(page);
            expect(shadow(page).querySelectorAll('.catalog article')).to.have.length(1);
            expect(qs(shadow(page), '.catalog article a').getAttribute('href')).to.equal(anchor.getAttribute('href'));
            searchModels.dispatchEvent(new CustomEvent('change', { detail: { value: 'custom:' + ref } }));
            await elementUpdated(page);
            expect(shadow(page).querySelectorAll('.catalog article')).to.have.length(mode === 'byok' ? 2 : 1);
            expect(qs(shadow(page), '.catalog [data-method]').getAttribute('data-method'))
                .to.equal(mode === 'byok' ? 'responses' : 'audio/speech');
            searchModels.dispatchEvent(new CustomEvent('change', { detail: { value: 'support RESPONSES' } }));
            await elementUpdated(page);
            expect(shadow(page).querySelectorAll('.catalog article')).to.have.length(1);
            expect(shadow(page).querySelectorAll('[data-method]')).to.have.length(1);
            qs(shadow(page), '[data-method=responses]').click();
            await elementUpdated(stack);
            const selected = qs(document, 'frontend-create-api-key-modal');
            await elementUpdated(selected);
            expect(selected._project).to.equal('support');
            expect(selected._grants).to.deep.equal({ 'test/Chat': ['responses'] });
            expect(selected._mode).to.equal(mode);
            const price = qs(shadow(selected), '.payment platform-price-chip');
            expect(price.getAttribute('action')).to.equal('model');
            expect(price.modelRoute).to.equal(mode);
            expect(price.closest('button, label')).to.equal(null);
            expect(selected.scrollWidth).to.be.at.most(width + 1);
            qs(shadow(selected), '.form-footer platform-button[variant=ghost]').click();
            await waitUntil(() => !document.querySelector('frontend-create-api-key-modal'));
            await openSection('ai-router-projects');
            await waitUntil(() => Boolean(shadow(page).querySelector('.projects[aria-busy=false] [data-project=support]')));
            for (const selector of ['.projects header platform-button', '.project-actions [data-action=limits]',
                '.project-actions [data-action=activity]']) checkControl(selector);
            const panel = qs(shadow(page), '[data-project=support]');
            expect(qs(panel, '[data-limit-change]').textContent).to.contain('team-admin');
            expect(activityRequests).to.equal(0);
            qs(panel, '[data-action=activity]').click();
            await waitUntil(() => Boolean(shadow(page).querySelector('.activity [role=alert]')));
            qs(shadow(page), '.activity platform-button').click();
            await waitUntil(() => shadow(page).querySelectorAll('.activity li').length === 2);
            const activity = qs(shadow(page), '.activity');
            expect(qs(activity, '[data-model-selection]').textContent).to.contain('lab/V3').and.contain('second');
            expect(activity.querySelectorAll('[data-model-selection]')).to.have.length(1);
            expect(getComputedStyle(qs(activity, 'h3')).color).to.equal(headingColor);
            expect(activity.querySelectorAll('[data-unit=cache-share]')).to.have.length(1);
            expect(qs(activity, '[data-unit=cache-share]').textContent).to.match(/50\s?%/);
            const share = qs(activity, '.receipt-usage [role=meter]');
            expect(share.getAttribute('aria-valuenow')).to.equal('100');
            expect(share.getAttribute('aria-valuemax')).to.equal('200');
            expect(qs(activity, '[data-unit=cache-read] b').textContent).to.equal('100');
            expect(qs(activity, '[data-unit=cache-write] b').textContent).to.equal('15');
            expect(activity.textContent).to.include(locale === 'ru' ? 'Обычный ввод 85' : 'Uncached input 85');
            expect(activity.querySelectorAll('.cache-writes')).to.have.length(1);
            expect(qs(activity, '.cache-writes').textContent).to.include(
                locale === 'ru' ? '30 мин — 10 · 12 ч — 5' : '30 min — 10 · 12 hr — 5',
            );
            expect(activity.textContent).to.include(locale === 'ru' ? 'Прокси заменён' : 'Proxy replaced');
            expect(activity.querySelectorAll('[data-effect=saving]')).to.have.length(mode === 'managed' ? 1 : 0);
            if (mode === 'managed') expect(qs(activity, '.cache-comparison').textContent).to.match(/0[.,]075/);
            expect(activity.querySelector('li:last-child .receipt-usage')).to.equal(null);
            expect(activity.textContent).to.include('200 / 30');
            expect(activity.querySelectorAll('[data-unit=reasoning]')).to.have.length(1);
            expect(qs(activity, '[data-unit=reasoning]').textContent).to.include('12');
            expect(qs(activity, '[data-unit=search]').textContent).to.include('0');
            expect(activity.querySelectorAll('.reconciled')).to.have.length(1);
            expect(activity.querySelectorAll('.receipt-id platform-button[icon=copy]')).to.have.length(2);
            const requestCopies: unknown[] = [];
            bus.subscribeAny(event => {
                if (event.type === CoreEvents.UI_CLIPBOARD_COPY_REQUESTED) requestCopies.push(event.payload);
            });
            qs(activity, 'li:last-child .receipt-id platform-button[icon=copy]').click();
            expect(requestCopies).to.have.length(1);
            expect(requestCopies[0]).to.include({ text: '00000000-0000-0000-0000-000000000004' });
            expect(activity.querySelectorAll('.price')).to.have.length(mode === 'managed' ? 1 : 0);
            if (mode === 'managed') {
                const pricing = qs(activity, '.price[data-source=tokens]');
                qs(pricing, 'summary').click();
                expect(pricing.hasAttribute('open')).to.equal(true);
                expect(pricing.querySelectorAll('dd')).to.have.length(6);
                expect(pricing.textContent).to.match(/10 × .*0[.,]0005/);
                expect(pricing.textContent).to.match(/0[.,]00625/);
                expect(qs(pricing, 'dl > div:last-child dd').textContent).to.match(/0[.,]105/);
                pricing.scrollIntoView();
                await aTimeout(200);
                await executeServerCommand('review-screenshot', {
                    path: `/tmp/router-pricing-${width}.png`, x: 0, y: 0, width, height: 844,
                });
                expect(page.scrollWidth).to.be.at.most(width + 1);
                qs(pricing, 'summary').click();
            } else {
                expect(activity.textContent).to.include(locale === 'ru' ? 'Прокси бесплатно' : 'Free proxy');
            }
            activity.scrollIntoView();
            await aTimeout(300);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-activity-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            expect(page.scrollWidth).to.be.at.most(width + 1);
            const input = qs(activity, '[data-field=request-id]');
            for (const value of ['invalid', ' 00000000-0000-0000-0000-000000000003 ']) {
                input.dispatchEvent(new CustomEvent('change', { detail: { value } }));
                await elementUpdated(page);
                expect(qs(activity, '[data-action=lookup]').disabled).to.equal(value === 'invalid');
            }
            qs(activity, '[data-action=lookup]').click();
            await waitUntil(() => Boolean(activity.querySelector('[role=status]')));
            expect(activity.querySelector('li')).to.equal(null);
            qs(activity, '[data-action=recent]').click();
            await waitUntil(() => activity.querySelectorAll('li').length === 2);
            if (mode === 'managed') {
                const usd = qs(activity, '.price[data-source=usd]');
                qs(usd, 'summary').click();
                expect(usd.textContent).to.match(/0[.,]00105 USD/);
                expect(usd.textContent).to.match(/× 1[.,]25/);
                expect(usd.textContent).to.match(/21[./]12[./]2026|12[./]21[./]2026/);
                expect(activity.querySelector('.cache-comparison')).to.equal(null);
                expect(page.scrollWidth).to.be.at.most(width + 1);
            }
            expect(qs(activity, '[data-action=newer]').disabled).to.equal(true);
            qs(activity, '[data-action=older]').click();
            await waitUntil(() => Boolean(activity.querySelector('[role=status]')));
            expect(qs(activity, '[data-action=older]').disabled).to.equal(true);
            qs(activity, '[data-action=newer]').click();
            await waitUntil(() => activity.querySelectorAll('li').length === 2);
            if (mode === 'managed') {
                const units = qs(activity, '.price[data-source=inference]');
                qs(units, 'summary').click();
                expect(units.textContent).to.match(/0[.,]035/);
                expect(qs(units, 'dd').textContent).to.equal('3');
                expect(page.scrollWidth).to.be.at.most(width + 1);
            }
            expect(qs(activity, '[data-unit=inference] b').textContent).to.equal('3');
            expect(qs(activity, '[data-unit=inference]').textContent).to.include(
                locale === 'ru' ? 'Символы для озвучки' : 'Speech characters',
            );
            expect(activity.querySelector('[data-unit=cache-read]')).to.equal(null);
            expect(activity.querySelector('[data-unit=cache-write]')).to.equal(null);
            expect(activity.textContent).not.to.include('— / —');
            activity.scrollIntoView();
            await aTimeout(300);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-units-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            qs(activity, '[data-action=attempts]').click();
            await waitUntil(() => activity.querySelectorAll('li').length === 2 && !activity.querySelector('[data-action=attempts]'));
            expect(qs(activity, '[data-field=request-id]').value).to.equal('00000000-0000-0000-0000-000000000004');
            expect(activityRequests).to.equal(7);
            qs(panel, '[data-action=activity]').click();
            await elementUpdated(page);
            expect(shadow(page).querySelector('.activity')).to.equal(null);
            expect(panel.textContent).to.include('69 / 100');
            expect(panel.textContent).to.include('46');
            qs(panel, '[data-action=limits]').click();
            await elementUpdated(stack);
            const editor = qs(document, 'frontend-router-project-limits-modal');
            await elementUpdated(editor);
            const form = shadow(editor);
            async function edit(field: string, value: string) {
                qs(form, `[data-field="${field}"]`).dispatchEvent(new CustomEvent('change', { detail: { value } }));
                await elementUpdated(editor);
            }
            await edit('quota', '0');
            await edit('cap', '1.123456789');
            await editor._performSave();
            expect(updates).to.have.length(0);
            await edit('quota', '80');
            await edit('cap', '1,00000001');
            expect(editor.formErrors).to.deep.equal({});
            await aTimeout(300);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-key-limits-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            expect(qs(form, 'form').scrollWidth).to.be.at.most(qs(form, 'form').clientWidth + 1);
            await editor._performSave();
            await elementUpdated(editor);
            expect(updates).to.deep.equal([{
                project_id: 'support', revision: 1, byok_daily_requests: 80, managed_daily_limit_rub: '1.00000001',
            }]);
            expect(editor._quota).to.equal('80');
            await waitUntil(() => Boolean(form.querySelector('[data-action=keep-draft]')));
            const conflict = qs(form, '[role=alert]');
            expect(conflict.textContent).to.include('150');
            expect(qs(form, 'form').textContent).not.to.include('{reset}');
            await editor._performSave();
            expect(updates).to.have.length(1);
            if (width === 390) {
                qs(conflict, '[data-action=accept-current]').click();
                await elementUpdated(editor);
                expect(editor._quota).to.equal('150');
                expect(editor.isDirty).to.equal(false);
                editor.closeAfterSave();
            } else {
                qs(conflict, '[data-action=keep-draft]').click();
                await elementUpdated(editor);
                expect(editor._quota).to.equal('80');
                expect(updates).to.have.length(1);
                await editor._performSave();
                expect(updates[1]).to.deep.equal({
                    project_id: 'support', revision: 2, byok_daily_requests: 80, managed_daily_limit_rub: '1.00000001',
                });
            }
            await elementUpdated(stack);
            await openSection('ai-router-keys');
            qs(shadow(page), `[data-mode="${mode}"]`).click();
            await elementUpdated(stack);
            const next = qs(document, 'frontend-create-api-key-modal');
            await elementUpdated(next);
            expect(next._mode).to.equal(mode);
            const reopened = shadow(next);
            await waitUntil(() => Boolean(reopened.querySelector('[data-field=project]')));
            qs(reopened, '[data-field=project]').dispatchEvent(new CustomEvent('change', { detail: { value: 'support' } }));
            await waitUntil(() => reopened.querySelectorAll('[data-method]').length === 4);
            expect(next._grants).to.deep.equal({});
            expect(shadow(next).querySelector('[data-field=mode]')).to.equal(null);
        });
    }
});
