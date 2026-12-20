import { setViewport } from '@web/test-runner-commands';
import { elementUpdated, expect, fixture, html } from '../../../../frontend_core/browser/helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../../../../frontend_core/browser/helpers/reset.js';
import { ensureTokensLoaded, qs, shadow } from '../../../../frontend_core/browser/helpers/dom.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { PlatformBottomNav } from '@platform/lib/components/layout/platform-bottom-nav.js';

const items = [
    { key: 'home', routeKey: 'home', icon: 'box', labelKey: 'platform.menu.apps' },
    { key: 'docs', routeKey: 'docs', icon: 'book-open', labelKey: 'platform.apps.documents.name' },
    { key: 'profile', sheet: 'platform.service_switcher', icon: 'user', labelKey: 'platform.mobile_nav.profile' },
];

describe('platform-bottom-nav', () => {
    beforeEach(() => {
        resetPlatformState();
        bootstrapTestBus();
    });

    it('selects the nearest tab, handles cycles and hides the bar only on excluded routes', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.ROUTER_ROUTES_REGISTERED, { routes: [
            { key: 'home', path: '' },
            { key: 'docs', path: 'docs', parent: 'home' },
            { key: 'item', path: 'docs/:id', parent: 'docs' },
            { key: 'loop', path: 'loop', parent: 'loop' },
        ] });
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'item' });
        const nav = await fixture<PlatformBottomNav>(html`
            <platform-bottom-nav .items=${items} .hideOnRoutes=${['loop']}></platform-bottom-nav>
        `);
        expect(nav).to.be.instanceOf(PlatformBottomNav);
        const root = shadow(nav);
        const tabs = root.querySelectorAll('button');
        expect(qs(root, '[aria-selected="true"]')).to.equal(tabs.item(1));
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'loop' });
        await elementUpdated(nav);
        expect(nav.hidden).to.equal(true);
        expect(root.querySelector('[aria-selected="true"]')).to.equal(null);
        bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey: 'home' });
        await elementUpdated(nav);
        expect(nav.hidden).to.equal(false);
        expect(qs(root, '[aria-selected="true"]')).to.equal(tabs.item(0));
    });

    it('uses a single row per tab in short wide windows without shrinking touch targets', async () => {
        const viewport = { width: innerWidth, height: innerHeight };
        await ensureTokensLoaded();
        try {
            await setViewport({ width: 740, height: 360 });
            const nav = await fixture<PlatformBottomNav>(html`<platform-bottom-nav .items=${items}></platform-bottom-nav>`);
            const root = shadow(nav);
            expect(innerHeight - nav.getBoundingClientRect().top).to.be.at.most(64);
            for (const tab of root.querySelectorAll('button')) {
                const icon = qs(tab, '.nav-tab-icon').getBoundingClientRect();
                const label = qs(tab, '.nav-tab-label').getBoundingClientRect();
                expect(tab.offsetHeight).to.be.at.least(48);
                expect(icon.right).to.be.lessThan(label.left);
                expect(label.width).to.be.greaterThan(0);
            }
            await setViewport({ width: 320, height: 568 });
            const tab = qs(root, 'button');
            expect(tab.offsetHeight).to.be.at.least(48);
            expect(qs(tab, '.nav-tab-icon').getBoundingClientRect().bottom)
                .to.be.at.most(qs(tab, '.nav-tab-label').getBoundingClientRect().top);
        } finally {
            await setViewport(viewport);
        }
    });
});
