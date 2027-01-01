/**
 * PlatformApp: static factories регистрация, монтирование platform-modal-stack,
 * defaultI18nNamespace.
 */

import { installFetchMock } from '../helpers/fake-fetch.js';
import { setViewport } from '@web/test-runner-commands';
import { html as litHtml } from 'lit';
import { fixture, html, expect, elementUpdated, waitUntil, aTimeout } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import { PlatformApp } from '@platform/lib/base/PlatformApp.js';
import type { PlatformAssistantStaticConfig } from '@platform/lib/base/PlatformApp.js';
import { createAsyncOp } from '@platform/lib/events/factories/async-op.js';
import { hasFactory } from '@platform/lib/events/factory-registry.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import lara from '../../../../apps/flows/bundles/lara/flow.json' with { type: 'json' };
import { WikiApp } from '../../../../apps/wiki/ui/app/wiki-app.js';
import { StockApp } from '../../../../apps/stock/ui/app/stock-app.js';
import { ShopApp } from '../../../../apps/shop/ui/app/shop-app.js';
import { NetworkleApp } from '../../../../apps/networkle/ui/app/networkle-app.js';
import { FlowsApp } from '../../../../apps/flows/ui/app/flows-app.js';
import { GeoApp } from '../../../../apps/geo/ui/app/geo-app.js';
import { FrontendApp } from '../../../../apps/frontend/ui/app/frontend-app.js';
import { OfficeApp } from '../../../../apps/office/ui/app/office-app.js';
import { RagApp } from '../../../../apps/rag/ui/app/rag-app.js';
import { SyncApp } from '../../../../apps/sync/ui/app/sync-app.js';
import { WorktrackerApp } from '../../../../apps/worktracker/ui/app/worktracker-app.js';
import { ensureTokensLoaded, q, qs, shadow, type TestEl } from '../helpers/dom.js';

const PLATFORM_ASSISTANT_BRANCH_MATRIX = Object.freeze([
    { serviceId: 'wiki', branchId: 'wiki', app: WikiApp },
    { serviceId: 'stock', branchId: 'stock', app: StockApp },
    { serviceId: 'shop', branchId: 'shop', app: ShopApp },
    { serviceId: 'frontend', branchId: 'console', app: FrontendApp },
    { serviceId: 'networkle', branchId: 'networkle', app: NetworkleApp },
    { serviceId: 'geo', branchId: 'geo', app: GeoApp },
    { serviceId: 'flows', branchId: 'flows', app: FlowsApp },
    { serviceId: 'sync', branchId: 'sync', app: SyncApp },
    { serviceId: 'rag', branchId: 'documents', app: RagApp },
    { serviceId: 'office', branchId: 'documents', app: OfficeApp },
    { serviceId: 'worktracker', branchId: 'worktracker', app: WorktrackerApp },
]);

describe('PlatformApp: factories', () => {
    beforeEach(() => resetPlatformState());

    it('static factories регистрируются в registry', async () => {
        const op = createAsyncOp({
            name: 'svc/test_app_op',
            silent: true,
            request: async () => ({ ok: true }),
        });
        class App extends PlatformApp {
            static defaultI18nNamespace = 'platform';
            static factories = [op];
            override getBaseUrl() { return '/frontend'; }
            override getRoutes() { return []; }
            override rendersUnauthenticated() { return true; }
            override renderRoute() { return litHtml`<div class="content">app</div>`; }
        }
        if (!customElements.get('frontend-core-test-app-1')) {
            customElements.define('frontend-core-test-app-1', App);
        }
        const el = await fixture<TestEl>(html`<frontend-core-test-app-1></frontend-core-test-app-1>`);
        expect(hasFactory('svc/test_app_op')).to.be.true;
        // bus поднят, slice op зарегистрирован
        const state = (getPlatformBus().getState() as Record<string, any>);
        expect(state[op.sliceKey]).to.exist;
        expect(el).to.exist;
    });

    it('требует уникальный sliceKey между factories и getServiceSlices()', async () => {
        const op = createAsyncOp({
            name: 'svc/test_collision_op',
            silent: true,
            request: async () => ({}),
        });
        class App extends PlatformApp {
            static defaultI18nNamespace = 'platform';
            static factories = [op];
            override getBaseUrl() { return '/frontend'; }
            override getRoutes() { return []; }
            override rendersUnauthenticated() { return true; }
            override getServiceSlices() {
                return { [op.sliceKey]: { reducer: (s: any) => s, initial: {} } };
            }
            override renderRoute() { return litHtml`<div></div>`; }
        }
        if (!customElements.get('frontend-core-test-app-2')) {
            customElements.define('frontend-core-test-app-2', App);
        }
        // Конструктор PlatformApp бросает на коллизии sliceKey ДО монтирования.
        expect(() => new App()).to.throw(/sliceKey/);
    });
});

describe('PlatformApp: render', () => {
    beforeEach(() => resetPlatformState());

    async function toastFixture() {
        class App extends PlatformApp {
            override getBaseUrl() { return '/frontend'; }
            override getRoutes() { return []; }
            override renderRoute() { return litHtml`<div></div>`; }
        }
        if (!customElements.get('frontend-core-test-toast-app')) customElements.define('frontend-core-test-toast-app', App);
        await ensureTokensLoaded();
        const root = await fixture<TestEl>(html`<div><input><frontend-core-test-toast-app></frontend-core-test-toast-app></div>`);
        const app = qs(root, 'frontend-core-test-toast-app');
        const input = qs(root, 'input');
        input.focus();
        const bus = getPlatformBus();
        const locale = bus.getState().i18n.locale;
        bus.dispatch(CoreEvents.I18N_LOCALE_LOADED, { locale, bundle: { platform: {}, common: { close: 'Close' } } });
        const show = (id: string, duration = 0, message = id) =>
            bus.dispatch(CoreEvents.UI_TOAST_SHOW, { id, message, duration });
        await elementUpdated(app);
        return { bus, input, app, show };
    }

    it('keeps a replacement alive when the previous deadline passes, then resumes after focus leaves', async () => {
        const { bus, app, show, input } = await toastFixture();
        show('save', 150);
        await elementUpdated(app);
        const first = qs(shadow(app), 'glass-toast');
        show('save', 0, 'Saved');
        show('next', 150);
        await elementUpdated(app);
        expect(first.isConnected).to.equal(false);
        const current = qs(shadow(app), 'glass-toast:last-child');
        const close = qs(shadow(current), 'button.close');
        close.focus();
        await aTimeout(250);
        expect(bus.getState().notify.toasts.map(item => item.message)).to.deep.equal(['Saved', 'next']);
        input.focus();
        await waitUntil(() => bus.getState().notify.toasts.length === 1);
        expect(bus.getState().notify.toasts[0]?.message).to.equal('Saved');
    });

    it('wraps long text above a focused lower field without taking focus or covering the header', async () => {
        const { app, show, input } = await toastFixture();
        input.style.cssText = 'position:fixed;bottom:15%;left:45%';
        show('long', 0, 'Документ'.repeat(12));
        show('short');
        await elementUpdated(app);
        const region = qs(shadow(app), '.toast-region');
        const first = qs(region, 'glass-toast:first-child');
        const last = qs(region, 'glass-toast:last-child');
        expect(document.activeElement).to.equal(input);
        expect(first.getBoundingClientRect().top).to.be.greaterThan(48);
        expect(last.getBoundingClientRect().bottom).to.be.lessThan(input.getBoundingClientRect().top);
        expect(last.getBoundingClientRect().width).to.be.lessThan(first.getBoundingClientRect().width);
        expect(region.scrollWidth).to.equal(region.clientWidth);
        expect(qs(shadow(last), 'button.close').getBoundingClientRect().height).to.be.at.least(48);
    });

    it('keeps global messages in one region, reconciles dismiss and clear, and preserves focus', async () => {
        const { app, show, input, bus } = await toastFixture();
        show('one');
        show('two');
        show('one');
        await elementUpdated(app);
        const region = qs(shadow(app), '[aria-live="polite"]');
        const messages = () => Array.from(region.querySelectorAll('glass-toast'));
        expect(messages()).to.have.length(2);
        const first = qs(region, 'glass-toast:first-child');
        const second = qs(region, 'glass-toast:last-child');
        expect(first.getBoundingClientRect().bottom).to.be.at.most(second.getBoundingClientRect().top);
        expect(document.activeElement).to.equal(input);
        bus.dispatch(CoreEvents.UI_TOAST_DISMISS, { id: 'one' });
        await elementUpdated(app);
        expect(messages()).to.deep.equal([second]);
        bus.dispatch(CoreEvents.UI_TOAST_CLEAR, {});
        await elementUpdated(app);
        expect(messages()).to.have.length(0);
        show('one');
        await elementUpdated(app);
        expect(messages()).to.have.length(1);
        qs(shadow(qs(region, 'glass-toast')), 'button.close').click();
        await waitUntil(() => bus.getState().notify.toasts.length === 0);
        expect(messages()).to.have.length(0);
    });

    it('every service launcher targets an installed Lara branch', () => {
        for (const entry of PLATFORM_ASSISTANT_BRANCH_MATRIX) {
            expect(lara.branches, entry.serviceId).to.have.own.property(entry.app.platformAssistant.branchId);
            expect(entry.app.platformAssistant).to.deep.include({
                serviceId: entry.serviceId,
                branchId: entry.branchId,
                showLauncher: true,
            });
            expect((entry.app.platformAssistant as PlatformAssistantStaticConfig).launcherPosition).to.not.equal('bottom-left');
        }
    });

    it('рендерит platform-spinner до AUTH_VALIDATED', async () => {
        class App extends PlatformApp {
            static defaultI18nNamespace = 'platform';
            static platformAssistant: PlatformAssistantStaticConfig = {
                serviceId: 'frontend',
                branchId: 'console',
                showLauncher: false,
            };
            override getBaseUrl() { return '/frontend'; }
            override getRoutes() { return []; }
            override renderRoute() { return litHtml`<div class="route-content">route</div>`; }
        }
        if (!customElements.get('frontend-core-test-app-3')) {
            customElements.define('frontend-core-test-app-3', App);
        }
        const el = await fixture<TestEl>(html`<frontend-core-test-app-3></frontend-core-test-app-3>`);
        expect(q(shadow(el), '.loading-container')).to.exist;
        expect(q(shadow(el), 'platform-spinner')).to.exist;
        expect(q(shadow(el), '.loading-text')).to.not.exist;
    });

    it('после AUTH_USER_LOADED рендерит renderRoute() + platform-modal-stack', async () => {
        class App extends PlatformApp {
            static defaultI18nNamespace = 'platform';
            static platformAssistant: PlatformAssistantStaticConfig = {
                serviceId: 'frontend',
                branchId: 'console',
                showLauncher: false,
            };
            override getBaseUrl() { return '/frontend'; }
            override getRoutes() { return []; }
            override renderRoute() { return litHtml`<div class="route-content">route</div>`; }
        }
        if (!customElements.get('frontend-core-test-app-4')) {
            customElements.define('frontend-core-test-app-4', App);
        }
        const el = await fixture<TestEl>(html`<frontend-core-test-app-4></frontend-core-test-app-4>`);
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, { user: { user_id: 'u1', name: 'A', company_id: 'c1' } });
        await elementUpdated(el);
        expect(qs(shadow(el), '.route-content')).to.exist;
        expect(qs(shadow(el), 'platform-modal-stack')).to.exist;
        const lara = qs(shadow(el), 'flow-ui-drawer');
        expect(lara).to.exist;
        expect(lara.config.branchId).to.equal('console');
        expect(lara.config.companyId).to.equal('c1');
        const route = (id: string) => getPlatformBus().dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, {routeKey:'detail', params:{id}});
        route('a');
        const pending = el._platformAssistantContextProvider();
        route('b');
        const error = await pending.catch((reason: unknown) => reason);
        expect(error).to.be.instanceOf(Error);
        expect((await el._platformAssistantContextProvider()).route_key).to.equal('detail');
    });

    it('на телефоне лента, пять вкладок и ассистент занимают разные области', async function () {
        this.timeout(12_000);
        await ensureTokensLoaded();
        const viewport = { width: window.innerWidth, height: window.innerHeight };
        class App extends PlatformApp {
            static defaultI18nNamespace = 'platform';
            static platformAssistant = { serviceId: 'frontend', branchId: 'console', showLauncher: true };
            static bottomNavItems = FrontendApp.bottomNavItems;
            override getBaseUrl() { return '/frontend'; }
            override getRoutes() { return []; }
            override renderRoute() { return litHtml`<div class="main">route</div>`; }
        }
        customElements.define('frontend-core-mobile-app', App);
        const api = installFetchMock();
        api.respondJson('GET', '/frontend/api/auth/me', {
            user_id: 'u1', name: 'A', company_id: 'c1', email: 'a@example.test', avatar_url: '', can_admin: false,
        });
        try {
            await setViewport({ width: 320, height: 640 });
            const app = await fixture<TestEl>(html`<frontend-core-mobile-app></frontend-core-mobile-app>`);
            getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, {
                user: { user_id: 'u1', name: 'A', company_id: 'c1' },
            });
            await elementUpdated(app);
            const root = shadow(app);
            const nav = qs(root, 'platform-bottom-nav');
            const drawer = qs(root, 'flow-ui-drawer');
            const launcher = qs(shadow(drawer), '.launcher');
            const tabs = shadow(nav).querySelectorAll('button');
            expect(tabs.length).to.equal(5);
            // Safari оставляет layout viewport прежним при уменьшенном visualViewport.
            app.style.setProperty('--app-vh', '490px');
            const bar = nav.getBoundingClientRect();
            expect(bar.bottom).to.be.at.most(app.getBoundingClientRect().bottom);
            const button = launcher.getBoundingClientRect();
            expect(qs(root, '.main').getBoundingClientRect().bottom).to.be.at.most(bar.top);
            expect(button.top).to.be.at.least(bar.top);
            expect(button.bottom).to.be.at.most(bar.bottom);
            for (const tab of tabs) {
                const rect = tab.getBoundingClientRect();
                expect(rect.width).to.be.at.least(48);
                expect(rect.height).to.be.at.least(48);
                expect(rect.right).to.be.at.most(button.left);
            }
            app.style.removeProperty('--app-vh');
            const lastTab = tabs.item(tabs.length - 1);
            for (const width of [521, 600, 767]) {
                await setViewport({ width, height: 820 });
                await waitUntil(() => launcher.getBoundingClientRect().right > width - 48);
                expect(drawer.getAttribute('data-drawer-gestures')).to.equal('off');
                expect(lastTab.getBoundingClientRect().right).to.be.at.most(launcher.getBoundingClientRect().left);
            }
            for (const width of [768, 1290]) {
                await setViewport({ width, height: 800 });
                await waitUntil(() => drawer.getAttribute('data-drawer-gestures') === 'on'
                    && launcher.getBoundingClientRect().right > width - 48);
                expect(launcher.getBoundingClientRect().bottom).to.be.greaterThan(752);
                const reserved = document.documentElement.style.getPropertyValue('--platform-launcher-inline-end-inset');
                expect(parseFloat(reserved)).to.be.within(58, 100);
            }
            await setViewport({ width: 320, height: 640 });
            await waitUntil(() => drawer.getAttribute('data-drawer-gestures') === 'off');
            const before = lastTab.getBoundingClientRect().right;
            expect(before).to.be.at.most(launcher.getBoundingClientRect().left);
            qs(shadow(drawer), 'platform-flow-ui').dispatchEvent(new Event('flow-ui-unavailable'));
            await elementUpdated(drawer);
            expect(launcher.isConnected).to.equal(false);
            expect(lastTab.getBoundingClientRect().right).to.be.greaterThan(before);
            await setViewport({ width: 1024, height: 768 });
            expect(nav.getClientRects().length).to.equal(0);
            expect(qs(root, '.main').getBoundingClientRect().height).to.equal(innerHeight);
        } finally {
            api.uninstall();
            await setViewport(viewport);
        }
    });

    it('не монтирует Lara на маршруте, исключённом route policy', async () => {
        class App extends PlatformApp {
            static defaultI18nNamespace = 'platform';
            static platformAssistant: PlatformAssistantStaticConfig = {
                serviceId: 'frontend',
                branchId: 'console',
                showLauncher: true,
            };
            override getBaseUrl() { return '/frontend'; }
            override getRoutes() { return []; }
            override shouldRenderPlatformAssistant() { return false; }
            override renderRoute() { return litHtml`<div class="public-route">public</div>`; }
        }
        if (!customElements.get('frontend-core-test-app-5')) {
            customElements.define('frontend-core-test-app-5', App);
        }
        const el = await fixture<TestEl>(html`<frontend-core-test-app-5></frontend-core-test-app-5>`);
        getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, {
            user: { user_id: 'u2', name: 'B', company_id: 'c2' },
        });
        await elementUpdated(el);
        expect(q(shadow(el), '.public-route')).to.exist;
        expect(q(shadow(el), 'flow-ui-drawer')).to.equal(null);
    });

    it('Sync keeps the assistant in the chat header and restores the launcher outside the channel', () => {
        expect(SyncApp.prototype.shouldShowAssistantLauncher('channel')).to.equal(false);
        expect(SyncApp.prototype.shouldShowAssistantLauncher('shell')).to.equal(true);
    });

    it('keeps a single assistant entry in the editor and evaluation headers', () => {
        for (const route of ['flow_canvas', 'flow_editor', 'flow_editor_branch', 'flow_evaluation', 'flow_evaluation_branch']) {
            expect(FlowsApp.prototype.shouldShowAssistantLauncher(route)).to.equal(false);
        }
        expect(FlowsApp.prototype.shouldShowAssistantLauncher('list')).to.equal(true);
    });

    it('service apps hide Lara on public guest routes', () => {
        expect(FrontendApp.prototype.shouldRenderPlatformAssistant.call({}, 'landing')).to.equal(false);
        expect(FrontendApp.prototype.shouldRenderPlatformAssistant.call({}, 'login')).to.equal(false);
        expect(FrontendApp.prototype.shouldRenderPlatformAssistant.call({}, 'dashboard')).to.equal(true);
        expect(SyncApp.prototype.shouldRenderPlatformAssistant.call({}, 'call_join')).to.equal(false);
        expect(SyncApp.prototype.shouldRenderPlatformAssistant.call({}, 'channel')).to.equal(true);
        expect(OfficeApp.prototype.shouldRenderPlatformAssistant.call({}, 'documents_public_preview')).to.equal(false);
        expect(OfficeApp.prototype.shouldRenderPlatformAssistant.call({}, 'documents')).to.equal(true);
    });
});

for (const entry of PLATFORM_ASSISTANT_BRANCH_MATRIX) {
    describe(`PlatformApp Lara mount: ${entry.serviceId}`, () => {
        beforeEach(() => resetPlatformState());

        it(`монтирует branch ${entry.branchId}`, async () => {
            class App extends PlatformApp {
                static defaultI18nNamespace = 'platform';
                static platformAssistant: PlatformAssistantStaticConfig = {
                    serviceId: entry.serviceId,
                    branchId: entry.branchId,
                    showLauncher: true,
                };
                override getBaseUrl() { return '/frontend'; }
                override getRoutes() { return []; }
                override renderRoute() { return litHtml`<div class="route-content">${entry.serviceId}</div>`; }
            }
            const tagName = `frontend-core-test-lara-${entry.serviceId}`;
            if (!customElements.get(tagName)) {
                customElements.define(tagName, App);
            }
            const el = await fixture<TestEl>((document.createElement(tagName) as TestEl));
            getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, {
                user: { user_id: 'u1', name: 'A', company_id: 'c1' },
            });
            await elementUpdated(el);
            const lara = qs(shadow(el), 'flow-ui-drawer');
            expect(lara).to.exist;
            expect(lara.config.branchId).to.equal(entry.branchId);
            expect(lara.config.serviceId).to.equal(entry.serviceId);
            expect(lara.config.showLauncher).to.equal(true);
        });
    });
}
