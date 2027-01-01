import { mockApiFetch } from '../helpers/fake-fetch.js';
import { elementUpdated, expect, fixture, html } from '../helpers/render.js';
import { ensureTokensLoaded, qs, qsa, settleAnimations, shadow, type TestEl } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { emulateMedia, sendKeys } from '@web/test-runner-commands';
import { CoreEvents, collectFactories, getPlatformBus } from '@platform/lib/events/index.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { providersResource } from '@platform/lib/events/resources/rag-providers.resource.js';
import { workItemCountsOp } from '@platform/lib/events/resources/work-items.resource.js';
import { shopOrdersListOp } from '../../../../apps/shop/ui/events/resources/shop.resource.js';
import '@platform/lib/components/platform-user.js';
import '../../../../apps/shop/ui/components/shop-sidebar.js';
import '../../../../apps/geo/ui/components/geo-sidebar.js';
import '../../../../apps/rag/ui/components/rag-sidebar.js';
import '../../../../apps/worktracker/ui/components/worktracker-sidebar.js';

describe('Service navigation', function () {
    this.timeout(15000);
    beforeEach(async () => {
        resetPlatformState();
        const factories = [providersResource, workItemCountsOp, shopOrdersListOp];
        for (const factory of factories) registerFactory(factory);
        bootstrapTestBus({ slices: collectFactories(factories).slices });
        await ensureTokensLoaded();
    });

    it('offers one support link across sidebar and compact profile layouts', async () => {
        const restore = mockApiFetch(async () => Response.json({ items: [] }), '/api/companies/me');
        try {
            getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, {
                user: { user_id: 'me', company_id: 'system', raw: { user_id: 'me', name: 'User' } },
            });
            for (const block of [true, false]) {
                const el = await fixture<TestEl>(html`<platform-user style="width:264px" ?block=${block}></platform-user>`);
                const root = shadow(el);
                qs(root, '.user-button').click();
                await elementUpdated(el);
                const entry = qs<HTMLAnchorElement>(root, block ? 'a.support-entry' : '.user-menu a[data-menu-action="support"]');
                expect(new URL(entry.href).pathname).to.equal('/sync/support');
                expect(qsa(root, 'a[href*="/sync/support"]')).to.have.length(1);
                expect(qsa(root, '.user-menu [data-menu-action="documentation"]')).to.have.length(1);
                el.remove();
            }
        } finally {
            restore();
        }
    });

    it('blocks shop-dependent items for both pointer and keyboard until a shop is selected', async () => {
        const bus = getPlatformBus();
        const el = await fixture<TestEl>(html`<shop-sidebar></shop-sidebar>`);
        const root = shadow(el);
        const actions: unknown[] = [];
        const stop = bus.subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, e => actions.push(e.payload));
        try {
            const home = qs(root, 'button:enabled');
            home.focus();
            const disabled = qsa(root, 'button:disabled');
            expect(disabled).to.have.length(5);
            for (const target of disabled) {
                target.focus();
                target.click();
                expect(root.activeElement).to.equal(home);
            }
            expect(actions).to.be.empty;
            bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'shop_menu', params: { shopId: 'alpha' } });
            await elementUpdated(el);
            expect(qsa(root, 'button:disabled')).to.be.empty;
            expect(qs(root, '[aria-current=page]')).to.equal(disabled[0]);
            const orders = qs(root, 'button.nav-item:nth-child(4)');
            expect(orders).to.equal(disabled[2]);
            orders.focus();
            await sendKeys({ press: 'Enter' });
            expect(actions).to.deep.equal([{ routeKey: 'shop_orders', params: { shopId: 'alpha' } }]);
            bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'shop_home', params: {} });
            await elementUpdated(el);
            orders.click();
            expect(actions).to.have.length(1);
        } finally {
            stop();
        }
    });

    it('shows the parent for details and updates counts without replacing a focused item', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'queue_detail', params: {} });
        const work = await fixture<TestEl>(html`<worktracker-sidebar></worktracker-sidebar>`);
        work.collapsed = false;
        await elementUpdated(work);
        const root = shadow(work);
        const items = qsa(root, 'button.nav-item');
        expect(qsa(root, '[aria-current=page]')).to.deep.equal([items[3]]);
        const inbox = qs(root, 'button.nav-item');
        inbox.focus();
        bus.dispatch(workItemCountsOp.events.SUCCEEDED, { result: { assigned_open_count: 2, queue_inbox_count: 1 } });
        await elementUpdated(work);
        expect(root.activeElement).to.equal(inbox);
        const badge = qs(inbox, '.nav-badge');
        expect(badge.textContent?.trim()).to.equal('3');
        expect(badge.offsetHeight).to.equal(20);
        expect(badge.offsetWidth).to.equal(20);
        bus.dispatch(workItemCountsOp.events.SUCCEEDED, { result: { assigned_open_count: 100, queue_inbox_count: 1 } });
        await elementUpdated(work);
        expect(badge.textContent?.trim()).to.equal('99+');
        expect(badge.offsetWidth).to.be.greaterThan(20);
        expect(badge.offsetHeight).to.equal(20);
        work.setAttribute('collapsed', '');
        await elementUpdated(work);
        expect(badge.offsetWidth).to.equal(8);
        expect(badge.offsetHeight).to.equal(8);
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'namespace_detail', params: {} });
        const rag = await fixture<TestEl>(html`<rag-sidebar></rag-sidebar>`);
        expect(qs(shadow(rag), '[aria-current=page]')).to.equal(qs(shadow(rag), '.nav-item'));
        expect(qsa(root, '[aria-current]')).to.be.empty;
    });

    it('keeps current, keyboard focus and press distinguishable with forced colors', async () => {
        const geo = await fixture<TestEl>(html`<geo-sidebar collapsed></geo-sidebar>`);
        const current = qs(shadow(geo), 'button[aria-current=page]');
        const frame = qs(shadow(geo), 'platform-service-sidebar');
        const rail = qs(shadow(frame), 'platform-sidebar');
        await settleAnimations(qs(shadow(rail), '.sidebar-nav'));
        expect(current.title).not.to.equal('');
        expect(current.title).to.equal(qs(current, '.nav-label').textContent);
        await emulateMedia({ forcedColors: 'active' });
        try {
            current.focus();
            const style = getComputedStyle(current);
            const rect = current.getBoundingClientRect();
            expect(style.textDecorationLine).to.include('underline');
            await sendKeys({ down: 'Space' });
            try {
                expect(style.borderStyle).to.equal('dashed');
                expect(style.outlineStyle).to.equal('solid');
                expect(current.getBoundingClientRect().toJSON()).to.deep.equal(rect.toJSON());
            } finally {
                await sendKeys({ up: 'Space' });
            }
        } finally {
            await emulateMedia({ forcedColors: 'none' });
        }
    });
});
