import { executeServerCommand, setViewport, sendKeys } from '@web/test-runner-commands';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { waitUntil, fixture, fixtureCleanup, html, expect, elementUpdated, aTimeout } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import '@platform/lib/components/platform-modal-stack.js';
import formRu from '../../../../core/i18n/translations/ru/form_modal.json' with { type: 'json' };
import formEn from '../../../../core/i18n/translations/en/form_modal.json' with { type: 'json' };
import ru from '../../../../core/i18n/translations/ru/frontend.json' with { type: 'json' };
import en from '../../../../core/i18n/translations/en/frontend.json' with { type: 'json' };
import { apiKeysResource, routerCatalogResource, routerProjectsResource, updateRouterLimitsOp } from '../../../../apps/frontend/ui/events/resources/api-keys.resource.js';
import '../../../../apps/frontend/ui/pages/api-keys/api-keys-page.js';

const original = platformWs.request;

describe('Router application grants', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('frontend');
        bootstrapTestBus({ factories: [apiKeysResource, routerCatalogResource, routerProjectsResource, updateRouterLimitsOp] });
        await ensureTokensLoaded();
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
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
        const page = await fixture<TestEl>(html`<frontend-api-keys-page router-only></frontend-api-keys-page>`);
        await elementUpdated(page);
        expect(shadow(page).querySelector('platform-empty-state[icon=lock]')).not.to.equal(null);
        expect(shadow(page).querySelector('[data-mode]')).to.equal(null);
        expect(calls).not.to.include('frontend/router_project_limits/list_requested');
        expect(calls).not.to.include('frontend/router_project_models/list_requested');
    });

    for (const [mode, width, locale, theme] of [
        ['byok', 390, 'ru', 'light'], ['managed', 1200, 'ru', 'dark'], ['managed', 320, 'en', 'dark'],
    ] as const) {
        it(`issues ${mode} at ${width}px`, async () => {
            const bus = getPlatformBus();
            const previous = bus.getState().i18n.translations[locale];
            bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, {
                locale, bundle: { ...previous, form_modal: locale === 'ru' ? formRu : formEn, frontend: locale === 'ru' ? ru : en },
            }, { source: 'system' });
            bus.dispatch(CoreEvents.I18N_LOCALE_CHANGED, { locale, default_namespace: 'frontend' }, { source: 'system' });
            document.documentElement.dataset.theme = theme;
            if (width === 320) document.documentElement.style.fontSize = '125%';
            await setViewport({ width, height: 844 });
            const project = {
                project_id: 'support', revision: 1, byok_daily_requests: 100, byok_admissions: 31, byok_remaining: 69,
                managed_daily_limit_rub: '50.00',
                managed: { charged_rub: '1.05', held_rub: '2', remaining_rub: '46.95', resets_at: '2026-12-22T00:00:00Z' },
            };
            const projects = () => Promise.resolve({ items: [project], total: 1 });
            const catalog = () => Promise.resolve({
                items: [{ project_id: 'support', [mode]: { 'test/Chat': ['chat/completions', 'responses'], 'test/Vector': ['embeddings'] },
                    [mode === 'managed' ? 'byok' : 'managed']: { hidden: ['audio/speech'] } }], total: 1,
            });
            const requests: unknown[] = [];
            platformWs.request = opts => {
                if (opts.type === 'frontend/router_project_limits/list_requested') return projects();
                if (opts.type === 'frontend/router_project_models/list_requested') return catalog();
                if (!isPlainRecord(opts.payload)) throw new TypeError('Expected key payload');
                requests.push(opts.payload);
                if (requests.length === 1) return Promise.reject(new WsTransportError('Offline'));
                return Promise.resolve({
                    ...opts.payload, key_id: 'sample', key_prefix: 'lnxr_prefix', secret: 'once',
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
            await change('mode', 'managed');
            await change('limit', '20,50');
            await change('mode', mode);
            await change('project', 'support');
            await waitUntil(() => root.textContent?.includes(mode === 'byok' ? '69' : '46') === true);
            expect(qs(root, '[data-field=project]').suggestions).to.include('support');
            await change('models', 'test/Chat, ve');
            expect(qs(root, '[data-field=models]').suggestions).to.deep.equal([
                { value: 'test/Chat, test/Vector', label: 'embeddings' },
            ]);
            await change('models', '*');
            await el._performSave();
            expect(requests).to.have.length(0);
            await change('models', 'test/Chat, test/Chat');
            qs(root, '[data-field=models]').dispatchEvent(new FocusEvent('focusout'));
            await elementUpdated(el);
            expect(qs(root, '[data-field=models]').value).to.equal('test/Chat');
            expect(qs(root, '[data-model-methods]').textContent).to.contain('chat/completions · responses');
            await change('methods', ['chat/completions', 'responses']);
            expect(el.formErrors).to.deep.equal({});
            await aTimeout(300);
            await sendKeys({ press: 'Tab' });
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-key-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            expect(qs(root, 'form').scrollWidth).to.be.at.most(qs(root, 'form').clientWidth + 1);
            await el._performSave();
            expect(requests).to.have.length(1);
            expect(el.isDirty).to.equal(true);
            expect(bus.getState().modals.stack).to.have.length(1);
            await el._performSave();
            expect(requests).to.have.length(2);
            const state = apiKeysResource.selectors.slice(bus.getState());
            const record = state.items[0];
            if (!record) throw new Error('Missing created key');
            expect(record.scopes).to.deep.equal(['router:invoke']);
            expect(record.router_policy?.billing_mode).to.equal(mode);
            expect(record.router_policy?.models).to.deep.equal(['test/Chat']);
            expect(record.router_policy?.daily_limit_rub).to.equal(mode === 'managed' ? '20.50' : undefined);
            expect(record).not.to.have.property('secret');
            expect(state.lastSecret?.secret).to.equal('once');
            await aTimeout(300);
            const router_budget = mode === 'managed' ? {
                charged_rub: '0.105', held_rub: '1', remaining_rub: '19.395', resets_at: '2027-01-01T00:00:00Z',
            } : null;
            const offsets: number[] = [];
            const updates: unknown[] = [];
            platformWs.request = opts => {
                if (opts.type === 'frontend/router_project_limits/list_requested') return projects();
                if (opts.type === 'frontend/router_project_models/list_requested') return catalog();
                if (opts.type === 'frontend/router_project_limits/update_requested') {
                    updates.push(opts.payload);
                    project.revision++;
                    return Promise.reject(new WsTransportError('Changed', 'router_limits_changed'));
                }
                if (!isPlainRecord(opts.payload)) throw new TypeError('Expected list payload');
                const { limit, offset } = opts.payload;
                if (typeof limit !== 'number' || typeof offset !== 'number') throw new TypeError('Missing pagination');
                offsets.push(offset);
                const items = offset === 0 ? Array.from({ length: limit }, (_, index) => ({
                    key_id: 'ordinary-' + index, key_prefix: 'hum_prefix', name: 'Platform',
                    created_at: record.created_at, scopes: ['rag:read'], last_used: null,
                })) : [{ ...record, router_budget }];
                return Promise.resolve({ items, total: limit + 1 });
            };
            bus.dispatch(CoreEvents.AUTH_LOGIN_SUCCEEDED, {
                user: { user_id: 'owner', company_id: 'company', canAdmin: true },
            }, { source: 'local' });
            const page = await fixture<TestEl>(html`<frontend-api-keys-page router-only></frontend-api-keys-page>`);
            await elementUpdated(page);
            await waitUntil(() => apiKeysResource.selectors.slice(bus.getState()).items.length === 201);
            await elementUpdated(page);
            expect(offsets).to.deep.equal([0, 200]);
            expect(shadow(page).querySelectorAll('tbody tr')).to.have.length(1);
            if (mode === 'managed') await waitUntil(() => shadow(page).textContent?.includes('395') === true);
            expect(shadow(page).querySelector('.info-banner')).to.equal(null);
            const details = qs(shadow(page), 'details');
            qs(details, 'summary').click();
            expect(details.textContent).to.include('test/Chat');
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-key-list-${width}.png`, x: 0, y: 0, width, height: 844,
            });
            bus.dispatch(apiKeysResource.events.REMOVED, { key_id: record.key_id }, { source: 'system' });
            expect(apiKeysResource.selectors.slice(bus.getState()).lastSecret).to.equal(null);
            await elementUpdated(page);
            expect(shadow(page).querySelector('.secret-banner')).to.equal(null);
            expect(qs(shadow(page), 'a').getAttribute('href')).to.equal('/settings?tab=ai_providers');
            expect(page.scrollWidth).to.be.at.most(width + 1);
            const heading = qs(shadow(page), '.key-modes h2');
            const token = document.createElement('span');
            token.style.color = 'var(--text-primary)';
            shadow(page).append(token);
            expect(getComputedStyle(heading).color).to.equal(getComputedStyle(token).color);
            token.remove();
            await aTimeout(300);
            await executeServerCommand('review-screenshot', {
                path: `/tmp/router-key-console-${width}.png`, x: 0, y: 0, width, height: 844,
            });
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
            const panel = qs(shadow(page), '[data-project=support]');
            expect(panel.textContent).to.include('69 / 100');
            expect(panel.textContent).to.include('46');
            qs(panel, 'platform-button').click();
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
            expect(qs(form, '[role=alert]').textContent).to.include((locale === 'ru' ? ru : en).router_limits.conflict);
            editor.closeAfterSave();
            await elementUpdated(stack);
            qs(shadow(page), `[data-mode="${mode}"]`).click();
            await elementUpdated(stack);
            const next = qs(document, 'frontend-create-api-key-modal');
            await elementUpdated(next);
            expect(next._mode).to.equal(mode);
            const reopened = shadow(next);
            qs(reopened, '[data-field=project]').dispatchEvent(new CustomEvent('change', { detail: { value: 'support' } }));
            await waitUntil(() => qs(reopened, '[data-field=models]').suggestions.length === 2);
            expect(qs(reopened, '[data-field=models]').suggestions).to.deep.equal([
                { value: 'test/Chat', label: 'chat/completions · responses' },
                { value: 'test/Vector', label: 'embeddings' },
            ]);
            expect(shadow(next).querySelector('[data-field=mode]')).to.equal(null);
        });
    }
});
