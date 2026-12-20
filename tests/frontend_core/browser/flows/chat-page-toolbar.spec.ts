/**
 * flows-chat-page mounts production `<platform-flow-ui>` for SPA profile
 * and builds breadcrumbs from flow/branch names (not routes.flow_chat="Flow").
 */
import { fixture, fixtureCleanup, html, expect, nextFrame, elementUpdated } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { flowsResource } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import '../../../../apps/flows/ui/pages/chat-page.js';
import { setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, q, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';

const FLOWS_CHAT_ROUTES = [
    { key: 'list', path: '', titleKey: 'routes.list' },
    { key: 'flow_chat', path: ':flowId', parent: 'list', titleKey: 'routes.flow_chat' },
    { key: 'flow_chat_branch', path: ':flowId/branch/:branchId', parent: 'list', titleKey: 'routes.flow_chat_branch' },
];

function seedRouter(routeKey: string, params: Record<string, string>) {
    const bus = getPlatformBus();
    bus.dispatch(CoreEvents.ROUTER_ROUTES_REGISTERED, { routes: FLOWS_CHAT_ROUTES });
    bus.dispatch(CoreEvents.ROUTER_ROUTE_CHANGED, { routeKey, params, pathname: '/', search: '' });
}

function seedFlow(bus: ReturnType<typeof bootstrapTestBus>, flow: Record<string, unknown>) {
    bus.dispatch('flows/flows/list_loaded', { items: [flow] });
}

function seedCompany() {
    getPlatformBus().dispatch(CoreEvents.AUTH_USER_LOADED, {
        user: { user_id: 'u-chat', name: 'Chat', company_id: 'cmp-chat' },
    });
}

function crumbLabels(chatPage: TestEl) {
    const crumbs = qs(shadow(chatPage), 'platform-breadcrumbs');
    return [...qsa(shadow(crumbs), '.breadcrumb-item')].map((node) =>
        node.textContent.trim(),
    );
}

describe('flows-chat-page Flow UI mount', () => {
    beforeEach(async () => {
        await resetPlatformState();
        bootstrapTestBus({ factories: [flowsResource] });
        seedCompany();
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('mounts platform-flow-ui display=page profile=spa', async () => {
        const el = await fixture<TestEl>(html`
            <flows-chat-page flow-id="demo-flow" branch-id="base"></flows-chat-page>
        `);
        await elementUpdated(el);
        const surface = q(shadow(el), 'platform-flow-ui');
        expect(surface).to.not.equal(null);
        expect(surface!.getAttribute('display')).to.equal('page');
        expect(surface!.getAttribute('profile')).to.equal('spa');
        expect(surface!.getAttribute('flow-id')).to.equal('demo-flow');
        expect(surface!.getAttribute('company-id')).to.equal('cmp-chat');
        // The outgoing document must never load this session under the next company's ID.
        getPlatformBus().dispatch(CoreEvents.AUTH_COMPANY_SWITCHED, { company_id: 'cmp-next' });
        await elementUpdated(el);
        await nextFrame();
        expect(getPlatformBus().getState().auth.activeCompanyId).to.equal('cmp-next');
        expect(q(shadow(el), 'platform-flow-ui')).to.equal(surface);
        expect(surface!.getAttribute('company-id')).to.equal('cmp-chat');
    });

    for (const event of [CoreEvents.AUTH_LOGGED_OUT, CoreEvents.AUTH_UNAUTHORIZED]) {
        it(`unmounts a private chat without interrupting ${event}`, async () => {
            const page = await fixture<TestEl>(html`
                <flows-chat-page flow-id="demo-flow" session-id="demo-flow:private"></flows-chat-page>
            `);
            const surface = qs(shadow(page), 'platform-flow-ui');
            expect(surface.getAttribute('context-id')).to.equal('private');
            const bus = getPlatformBus();
            const observed: string[] = [];
            const stop = bus.subscribeType(event, item => observed.push(item.type));
            try {
                bus.dispatch(event, null);
                await elementUpdated(page);
                expect(observed).to.deep.equal([event]);
                expect(bus.getState().auth.user).to.equal(null);
                expect(surface.isConnected).to.equal(false);
                expect(q(shadow(page), 'flow-ui-workspace')).to.equal(null);
            } finally {
                stop();
            }
        });
    }

    it('shows the full support title without growing the phone toolbar', async () => {
        await ensureTokensLoaded();
        const name = 'Поддержка по возвратам';
        seedRouter('flow_chat', { flowId: 'return_support' });
        seedFlow(getPlatformBus(), { flow_id: 'return_support', name });
        const initial = { width: window.innerWidth, height: window.innerHeight };
        try {
            await setViewport({ width: 402, height: 660 });
            const page = await fixture<TestEl>(html`
                <flows-chat-page flow-id="return_support" branch-id="base" style="display:block;width:100vw"></flows-chat-page>
            `);
            const button = qs(shadow(page), '.agent-switch');
            const title = qs(button, '.label span');
            const header = qs(shadow(qs(shadow(page), 'flow-ui-workspace')), 'header');
            expect(button.title).to.equal(name);
            expect(title.textContent.trim()).to.equal(name);
            for (const width of [402, 390, 360, 320]) {
                await setViewport({ width, height: 660 });
                await document.fonts.ready;
                await nextFrame();
                expect(title.scrollWidth, String(width)).to.be.at.most(title.clientWidth);
                expect(title.scrollHeight, String(width)).to.be.at.most(title.clientHeight);
                expect(header.scrollWidth).to.be.at.most(header.clientWidth);
                expect(header.getBoundingClientRect().height).to.be.at.most(54);
                expect(button.getBoundingClientRect().height).to.be.at.least(44);
            }
            qs(shadow(page), 'platform-button.tools').click();
            await elementUpdated(page);
            await nextFrame();
            const utilities = qs(shadow(page), '.utilities');
            const profile = qs(utilities, 'platform-button.profile');
            expect(utilities.scrollWidth).to.be.at.most(utilities.clientWidth);
            expect(profile.getBoundingClientRect().height).to.be.at.least(44);
            const opened: unknown[] = [];
            const stop = getPlatformBus().subscribeType(CoreEvents.UI_BOTTOM_SHEET_OPEN_REQUESTED, event => opened.push(event.payload));
            try {
                profile.click();
                expect(opened).to.deep.equal([{ kind: 'platform.service_switcher', props: null }]);
            } finally {
                stop();
            }
        } finally {
            await setViewport(initial);
        }
    });

    it('breadcrumbs use flow name and branch name, not generic Flow/Flow', async () => {
        const bus = getPlatformBus();
        seedRouter('flow_chat_branch', { flowId: 'example_graph', branchId: 'orders_only' });
        seedFlow(bus, {
            flow_id: 'example_graph',
            name: 'Пример графового агента',
            branches: {
                orders_only: { name: 'Только заказы', description: 'orders' },
            },
        });

        const el = await fixture<TestEl>(html`
            <flows-chat-page
                flow-id="example_graph"
                branch-id="orders_only"
            ></flows-chat-page>
        `);
        await elementUpdated(el);
        await elementUpdated(qs(shadow(el), 'platform-breadcrumbs'));

        expect(crumbLabels(el)).to.deep.equal([
            'routes.list',
            'Пример графового агента',
            el.t('chat_page.branch', { name: 'Только заказы' }),
        ]);
    });
});
