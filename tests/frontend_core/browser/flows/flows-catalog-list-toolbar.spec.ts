/**
 * flows-catalog-list — inline help in search toolbar (no external .catalog-help).
 */

import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { fixture, html, expect } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { collectFactories } from '@platform/lib/events/factories/register.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { flowsResource, branchRemoveOp } from '../../../../apps/flows/ui/events/resources/flows.resource.js';
import '../../../../apps/flows/ui/components/flows-catalog-list.js';
import {q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';

const CATALOG_FACTORIES = [flowsResource, branchRemoveOp];

describe('flows-catalog-list search toolbar', () => {
    beforeEach(() => {
        resetPlatformState();
        for (const factory of CATALOG_FACTORIES) {
            registerFactory(factory);
        }
        const collected = collectFactories(CATALOG_FACTORIES);
        bootstrapTestBus({ slices: collected.slices, effects: [] });
    });

    for (const mode of ['sidebar', 'picker']) {
        it(`highlights changed and added agents only within the active company in ${mode}`, async () => {
            const bus = getPlatformBus();
            const selectCompany = (company_id: string) => bus.dispatch(CoreEvents.AUTH_USER_LOADED,
                {user: {user_id: 'u1', name: 'Tester', company_id,
                    raw: {user_id: 'u1', emails: ['tester@example.com']}}}, {source: 'system'});
            selectCompany('one');
            const el = await fixture<TestEl>(html`<flows-catalog-list mode=${mode}></flows-catalog-list>`);
            const root = shadow(el);
            const first = {flow_id: 'delivery', name: 'Delivery', version: 'v1', branches: {}};
            const second = {...first, flow_id: 'stock', name: 'Stock'};
            const marks = () => qsa(root, '[data-remote-change]').map(node => node.getAttribute('data-catalog-id'));
            bus.dispatch('flows/flows/list_loaded', {items: [first, second], total: 2});
            await el.updateComplete;
            bus.dispatch('flows/flows/list_loaded', {items: [second, first], total: 2});
            await el.updateComplete;
            expect(marks()).to.deep.equal([]);
            bus.dispatch('flows/flows/item_loaded', {item: {...first, version: 'v2', description: 'Updated'}});
            await el.updateComplete;
            expect(marks()).to.deep.equal(['delivery']);
            bus.dispatch('flows/flows/item_loaded', {item: {...first, flow_id: 'new'}});
            await el.updateComplete;
            expect(marks()).to.deep.equal(['delivery', 'new']);
            selectCompany('two');
            await el.updateComplete;
            expect(marks()).to.deep.equal([]);
        });
    }

    it('clears cards and the index only for an explicit access denial, then reloads', async () => {
        const el = await fixture<TestEl>(html`<flows-catalog-list mode="sidebar"></flows-catalog-list>`);
        const root = shadow(el);
        const bus = getPlatformBus();
        const page = { items: [{ flow_id: 'orders', name: 'Orders', branches: {} }], total: 1 };
        bus.dispatch('flows/flows/list_loaded', page);
        bus.dispatch('flows/flows/list_failed', { message: 'forbidden' });
        await el.updateComplete;
        expect(q(root, 'flow-card')).to.exist;
        bus.dispatch('flows/flows/list_failed', { message: 'Denied', error_code: 'forbidden' });
        await el.updateComplete;
        expect(q(root, 'flow-card')).to.equal(null);
        expect(q(root, 'platform-empty-state[icon="lock"]')).to.exist;
        expect(flowsResource.selectors.slice(bus.getState()).byId).to.deep.equal({});
        expect(flowsResource.selectors.slice(bus.getState()).listTotal).to.equal(null);
        qs(shadow(qs(root, '[data-action="retry"]')), 'button').click();
        await el.updateComplete;
        expect(q(root, 'platform-empty-state[loading]')).to.exist;
        bus.dispatch('flows/flows/list_loaded', page);
        await el.updateComplete;
        expect(q(root, 'flow-card')).to.exist;
    });

    it('distinguishes pending, failure with retry and a confirmed empty catalog', async () => {
        const el = await fixture<TestEl>(html`<flows-catalog-list mode="sidebar"></flows-catalog-list>`);
        const root = shadow(el);
        const bus = getPlatformBus();
        expect(q(root, 'platform-empty-state[compact][loading]')).to.exist;
        bus.dispatch('flows/flows/list_requested', null);
        bus.dispatch('flows/flows/list_failed', { message: 'offline' });
        await el.updateComplete;
        qs(shadow(qs(root, '[data-action="retry"]')), 'button').click();
        await el.updateComplete;
        expect(q(root, 'platform-empty-state[loading]')).to.exist;
        bus.dispatch('flows/flows/list_loaded', { items: [{ flow_id: 'internal', hidden: true }], total: 1 });
        await el.updateComplete;
        expect(q(root, 'flow-card')).to.equal(null);
        expect(q(root, 'platform-empty-state[icon="workflow"]')).to.exist;
        expect(q(root, '[data-action="retry"]')).to.equal(null);
        qs(shadow(qs(root, '[data-action="refresh"]')), 'button').click();
        await el.updateComplete;
        expect(q(root, 'platform-empty-state[loading]')).to.exist;
    });

    it('keeps readable cards on refresh failure and supports clearing an empty search', async () => {
        const el = await fixture<TestEl>(html`<flows-catalog-list mode="sidebar"></flows-catalog-list>`);
        const root = shadow(el);
        const bus = getPlatformBus();
        const page = { items: [{ flow_id: 'orchard', name: 'Garden', branches: { main: { name: 'Main' } } }], total: 1 };
        bus.dispatch('flows/flows/list_loaded', page);
        await el.updateComplete;
        const card = qs(root, 'flow-card');
        await card.updateComplete;
        const disclosure = qs(shadow(card), '[data-action="toggle-branches"]');
        await disclosure.updateComplete;
        const toggle = qs(shadow(disclosure), 'button');
        toggle.click();
        await el.updateComplete;
        await card.updateComplete;
        await disclosure.updateComplete;
        expect(toggle.getAttribute('aria-expanded')).to.equal('true');
        bus.dispatch('flows/flows/list_requested', null);
        bus.dispatch('flows/flows/list_failed', { message: 'offline' });
        await el.updateComplete;
        expect(q(root, 'flow-card')).to.equal(card);
        expect(q(root, '[data-action="retry"]')).to.exist;
        bus.dispatch('flows/flows/list_loaded', page);
        qs(root, 'platform-modal-search-field').dispatchEvent(new CustomEvent('change', { detail: { value: 'no-match' } }));
        await el.updateComplete;
        expect(q(root, 'flow-card')).to.equal(null);
        qs(shadow(qs(root, '[data-action="clear"]')), 'button').click();
        await el.updateComplete;
        expect(q(root, 'flow-card')).to.exist;
        expect(qs(root, 'platform-modal-search-field').value).to.equal('');
    });

    it('toolbar has search with inline help and create button only', async () => {
        const el = await fixture<TestEl>(html`
            <flows-catalog-list mode="sidebar"></flows-catalog-list>
        `);
        await el.updateComplete;

        const toolbar = q(shadow(el), '.flows-toolbar');
        expect(toolbar).to.not.equal(null);
        expect(q(toolbar!, '.catalog-help')).to.equal(null);
        expect(qsa(toolbar!, 'platform-modal-search-field').length).to.equal(1);
        expect(qsa(toolbar!, 'platform-button').length).to.equal(1);

        const search = q(toolbar!, 'platform-modal-search-field');
        const helpHint = q(toolbar!, 'platform-help-hint');
        expect(helpHint).to.not.equal(null);
        expect(search!.contains(helpHint)).to.equal(true);
    });
});
