import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getDefaultI18nNamespace, setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { sendKeys, sendMouse, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/platform-modal-stack.js';
import '@platform/lib/components/platform-services-launcher.js';
import '@platform/lib/components/platform-services-modal.js';
import '@platform/lib/components/layout/platform-sidebar.js';
import '@platform/lib/components/layout/platform-sidebar-nav-tree.js';
import '@platform/lib/components/layout/platform-top-bar.js';

describe('platform service-shell', function () {
    this.timeout(15000);
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    it('marks just the active service and keeps desktop installation after the mobile grid', async () => {
        const previous = getDefaultI18nNamespace();
        try {
            setDefaultI18nNamespace('stock_tsd');
            const el = await fixture<TestEl>(html`<platform-services-launcher layout="menu" style="width:280px">
            </platform-services-launcher>`);
            const root = shadow(el);
            const current = qsa(root, '[aria-current="true"]');
            expect(current).to.have.length(1);
            expect(current[0]?.getAttribute('data-service-id')).to.equal('stock');
            const desktop = qs(root, '[data-service-id="linnex-agent"]');
            expect(desktop.nextElementSibling).to.equal(null);
            expect(desktop.offsetWidth).to.equal(qs(root, '.grid').offsetWidth);
            el.layout = 'catalog';
            await elementUpdated(el);
            expect(qsa(root, '[aria-current]')).to.be.empty;
        } finally {
            setDefaultI18nNamespace(previous);
        }
    });

    it('preserves real links, disabled semantics, stable press geometry and a single keyboard activation', async () => {
        const el = await fixture<TestEl>(html`<platform-services-launcher
            .includeServiceIds=${['networkle', 'wiki']} .disabledById=${{ wiki: true }}
        ></platform-services-launcher>`);
        expect(qs(shadow(el), 'a[href][data-service-id="networkle"]').href).to.contain('networkle');
        el.navigateMode = 'event-only';
        await elementUpdated(el);
        const calls: string[] = [];
        el.addEventListener('service-launch', e => calls.push((e as CustomEvent).detail.serviceId));
        qs(shadow(el), 'button:disabled').click();
        const tile = qs(shadow(el), 'button:enabled');
        const icon = qs(tile, '.icon-wrap');
        const rect = icon.getBoundingClientRect();
        expect(getComputedStyle(icon).boxShadow).to.include('inset');
        await sendMouse({ type: 'move', position: [Math.round(rect.x + 8), Math.round(rect.y + 8)] });
        await sendMouse({ type: 'down' });
        try {
            expect(getComputedStyle(tile).boxShadow).to.include('inset');
            expect(getComputedStyle(icon).boxShadow).to.equal('none');
            expect(icon.getBoundingClientRect().toJSON()).to.deep.equal(rect.toJSON());
            await sendMouse({ type: 'move', position: [1, 1] });
        } finally {
            await sendMouse({ type: 'up' });
        }
        expect(calls).to.deep.equal([]);
        tile.focus();
        await sendKeys({ press: 'Space' });
        expect(calls).to.deep.equal(['networkle']);
    });

    it('uses the same links in the catalog and compact grid, keeping product info separate', async () => {
        await setViewport({ width: 1120, height: 800 });
        const el = await fixture<TestEl>(html`<platform-services-launcher layout="catalog"
            .includeServiceIds=${['flows', 'wiki', 'documents']} .disabledById=${{ wiki: true }}
        ></platform-services-launcher>`);
        const root = shadow(el);
        const link = qs(root, 'a[data-service-id="flows"]');
        const info = qs(root, '.catalog-info');
        expect(info.offsetWidth).to.be.greaterThan(0);
        expect(link.contains(info)).to.equal(false);
        expect(qs(root, 'button[data-service-id="wiki"]').disabled).to.equal(true);
        const actions: string[] = [];
        el.addEventListener('product-info', event => actions.push((event as CustomEvent).detail.product));
        info.focus();
        await sendKeys({ press: 'Enter' });
        expect(actions).to.deep.equal(['agents']);
        el.style.width = '320px';
        expect(info.offsetWidth).to.equal(0);
        expect(qs(root, 'a[data-service-id="flows"]')).to.equal(link);
        expect(qs(root, '.grid').scrollWidth).to.be.at.most(321);
        expect(qsa(root, '[data-service-id]')).to.have.length(3);
    });

    it('reports observed availability without changing the action name or guessing a status', async () => {
        const el = await fixture<TestEl>(html`<platform-services-launcher layout="catalog"
            .includeServiceIds=${['flows', 'wiki', 'documents']}
            .healthByServiceId=${{ flows: 'healthy', wiki: 'unhealthy' }}
        ></platform-services-launcher>`);
        const root = shadow(el);
        const flows = qs(root, '[data-service-id="flows"]');
        const wiki = qs(root, '[data-service-id="wiki"]');
        const docs = qs(root, '[data-service-id="documents"]');
        expect(qs(flows, 'img').getAttribute('src')).to.equal('/static/core/assets/service_logos/agents_logo.svg');
        expect(flows.getAttribute('aria-description')).to.be.a('string').and.not.empty;
        expect(wiki.getAttribute('aria-description')).to.not.equal(flows.getAttribute('aria-description'));
        expect(qs(wiki, '.health-dot.down').title).to.equal(wiki.getAttribute('aria-description'));
        expect(docs.hasAttribute('aria-description')).to.equal(false);
        expect(docs.querySelector('.health-dot')).to.equal(null);
        const name = wiki.getAttribute('aria-label');
        el.healthByServiceId = { wiki: 'healthy' };
        await elementUpdated(el);
        expect(wiki.getAttribute('aria-label')).to.equal(name);
        expect(wiki.querySelector('.health-dot.down')).to.equal(null);
        expect(wiki.hasAttribute('aria-description')).to.equal(true);
    });

    it('switches company inside the real catalog and restores the sidebar trigger', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'system' });
        await fixture(html`<platform-modal-stack></platform-modal-stack>`);
        const el = await fixture<TestEl>(html`<platform-sidebar logo-text="Linnex" logo-opens-services></platform-sidebar>`);
        const trigger = qs(shadow(el), '.sidebar-logo-hit');
        trigger.focus();
        trigger.click();
        await waitUntil(() => document.querySelector('platform-services-modal') !== null);
        const modal = qs(document, 'platform-services-modal');
        await elementUpdated(modal);
        const launcher = qs(shadow(modal), 'platform-services-launcher');
        await elementUpdated(launcher);
        const system = qs(shadow(launcher), '[data-service-id="grafana"]');
        bus.dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'acme' });
        await elementUpdated(launcher);
        expect(system.isConnected).to.be.false;
        expect(qsa(shadow(launcher), '[data-service-id="inference"]')).to.be.empty;
        qs(shadow(launcher), 'button[data-service-id="networkle"]').focus();
        await sendKeys({ press: 'Escape' });
        await waitUntil(() => !modal.isConnected && shadow(el).activeElement === trigger, 'restore logo');
    });

    it('retains the collapse control and reports the new state once', async () => {
        const el = await fixture<TestEl>(html`<platform-sidebar logo-text="Linnex"></platform-sidebar>`);
        const btn = qs(shadow(el), '.collapse-btn');
        const changes: boolean[] = [];
        el.addEventListener('collapse-change', e => changes.push((e as CustomEvent).detail.collapsed));
        btn.focus();
        await sendKeys({ press: 'Enter' });
        await elementUpdated(el);
        expect(shadow(el).activeElement).to.equal(btn);
        expect(btn.getAttribute('aria-expanded')).to.equal('false');
        expect(changes).to.deep.equal([true]);
    });

    it('distinguishes overlapping routes, keeps one current leaf and exposes folded labels', async () => {
        const nodes = [{ id: 'sales', label: 'Sales', children: ['item', 'subitem'].map(routeKey =>
            ({ id: routeKey, label: routeKey, routeKey, search: '?q=1' })) }];
        const tree = await fixture<TestEl>(html`<platform-sidebar-nav-tree .nodes=${nodes}
            active-path="subitem?q=1"></platform-sidebar-nav-tree>`);
        const root = shadow(tree);
        const group = qs(root, '.nav-tree-group-toggle');
        const selected = () => qsa(root, '[aria-current="page"]').map(btn => btn.dataset.routeKey);
        expect(selected()).to.deep.equal(['subitem']);
        const picks: unknown[] = [];
        tree.addEventListener('pick', e => picks.push((e as CustomEvent).detail));
        qs(root, '[aria-current]').click();
        expect(picks).to.deep.equal([{ id: 'subitem', routeKey: 'subitem', search: '?q=1' }]);
        group.click();
        await elementUpdated(tree);
        expect(group.getAttribute('aria-expanded')).to.equal('false');
        expect(selected()).to.be.empty;
        group.click();
        tree.collapsed = true;
        await elementUpdated(tree);
        expect(group.getAttribute('aria-label')).to.equal('Sales');
        expect(group.getAttribute('aria-expanded')).to.equal('false');
        tree.collapsed = false;
        await elementUpdated(tree);
        expect(selected()).to.deep.equal(['subitem']);
        expect(group.getAttribute('aria-expanded')).to.equal('true');
    });

    it('keeps back and the right action reachable at 320px, commits only a completed edge swipe', async () => {
        await setViewport({ width: 320, height: 600 });
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.ROUTER_ROUTES_REGISTERED, { routes: [
            { key: 'list', path: '' }, { key: 'item', path: 'item', parent: 'list' },
        ] });
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'item', params: {} });
        const title = 'Details '.repeat(40);
        const el = await fixture<TestEl>(html`<platform-top-bar .titleText=${title}>
            <button slot="right">Save</button></platform-top-bar>`);
        const heading = qs(shadow(el), 'h1');
        expect(heading.textContent).to.equal(title);
        expect(heading.scrollWidth).to.be.greaterThan(heading.clientWidth);
        expect(qs(shadow(el), 'button').getBoundingClientRect().right).to.be.at.most(heading.getBoundingClientRect().left);
        expect(qs(el, 'button').getBoundingClientRect().right).to.be.at.most(320);
        let backs = 0;
        el._onBackClick = () => { backs++; };
        const touch = (type: string, clientX: number, clientY = 20) => {
            const point = { identifier: 1, target: el, clientX, clientY };
            const active = type === 'touchstart' || type === 'touchmove';
            let event: Event;
            try {
                const finger = new Touch(point);
                event = new TouchEvent(type, { bubbles: true, changedTouches: [finger], touches: active ? [finger] : [] });
            } catch (error) {
                // WebKit exposes Touch but forbids its construction. Still exercise the document listeners.
                if (!(error instanceof TypeError)) throw error;
                const list = (present: boolean) => ({
                    length: present ? 1 : 0,
                    item: (i: number) => present && i === 0 ? point : null,
                });
                event = Object.assign(new Event(type, { bubbles: true }), {
                    changedTouches: list(true), touches: list(active),
                });
            }
            el.dispatchEvent(event);
        };
        touch('touchstart', 8);
        touch('touchmove', 110);
        touch('touchcancel', 110);
        touch('touchstart', 8);
        touch('touchmove', 65, 100);
        touch('touchend', 110);
        expect(backs).to.equal(0);
        touch('touchstart', 8);
        touch('touchend', 110);
        expect(backs).to.equal(1);
        await fixture(html`<platform-modal-stack></platform-modal-stack>`);
        bus.dispatch(CoreEvents.UI_MODAL_OPEN, { kind: 'platform.services', props: {} });
        await waitUntil(() => el.inert || el._layerOpen);
        touch('touchstart', 8);
        touch('touchend', 110);
        expect(backs).to.equal(1);
        await sendKeys({ press: 'Escape' });
    });
});
