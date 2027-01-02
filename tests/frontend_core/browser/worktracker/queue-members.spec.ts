import {setViewport} from '@web/test-runner-commands';
import {CoreEvents, TEAM_EVENTS} from '@platform/lib/events/index.js';
import {platformWs} from '@platform/lib/events/effects/ws.effect.js';
import {worktrackerWorkItemFactories} from '@platform/lib/events/resources/work-items.resource.js';
import {
    workQueuesResource, workQueueMembersListOp, workQueueMemberAddOp, workQueueMemberRemoveOp,
} from '@platform/lib/events/resources/work-queues.resource.js';
import {ensureTokensLoaded, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';
import {bootstrapLocalizedTestBus} from '../helpers/reset.js';
import {elementUpdated, expect, fixture, fixtureCleanup, html, waitUntil} from '../helpers/render.js';
import '../../../../apps/worktracker/ui/pages/queue-detail-page.js';
import '../../../../apps/worktracker/ui/pages/queues-page.js';

describe('Queue membership', function () {
    this.timeout(15000);
    const request = platformWs.request;
    const queue = {company_id: 'system', work_queue_id: 'q', work_queue_slug: 'sync-support',
        owner_user_id: 'lead', name: 'Поддержка'};
    const member = (user_id: string, role = 'member') => ({
        work_queue_id: 'q', member: {actor_kind: 'user', user_id}, role,
    });

    afterEach(() => {
        fixtureCleanup();
        platformWs.request = request;
    });

    async function open(actor: string, visible = true) {
        const bus = await bootstrapLocalizedTestBus('worktracker', {
            factories: [...worktrackerWorkItemFactories, workQueuesResource, workQueueMembersListOp,
                workQueueMemberAddOp, workQueueMemberRemoveOp],
        });
        await ensureTokensLoaded();
        await setViewport({width: 390, height: 844});
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: actor, company_id: 'system', raw: {user_id: actor}}});
        bus.dispatch(TEAM_EVENTS.MEMBERS_LOADED, {items: ['lead', 'peer', 'new', 'bot'].map(user_id => ({
            user_id, name: user_id, email: user_id + '@example.test', is_flow_employee: user_id === 'bot',
        }))});
        const access = {visible};
        const changes: unknown[] = [];
        const calls: string[] = [];
        const page = (items: unknown[]) => Promise.resolve({items, total: items.length, limit: 100, offset: 0});
        platformWs.request = ({type, payload}) => {
            calls.push(type);
            if (type === 'worktracker/work_queues/list_requested') return page(access.visible ? [queue] : []);
            if (type === 'worktracker/work_items/list_requested') return page([]);
            if (type === 'worktracker/work_queues/members_list_requested') return page([member('lead', 'owner'), member('peer')]);
            if (type === 'worktracker/work_queues/member_add_requested') {
                changes.push(payload);
                return Promise.resolve(member('new'));
            }
            throw new Error('Unexpected request ' + type);
        };
        const el = await fixture<TestEl>(html`<worktracker-queue-detail-page work-queue-id="q"></worktracker-queue-detail-page>`);
        const root = shadow(el);
        await waitUntil(() => visible ? !!root.querySelector('.member-row') : !!root.textContent?.includes('недоступна'));
        return {el, root, calls, changes, bus, access};
    }

    it('only offers eligible people to the owner and applies the returned membership once', async () => {
        const {root, changes} = await open('lead');
        expect(qsa(root, 'worktracker-response-policy')).to.have.length(1);
        const rows = qsa(root, '.member-row');
        expect(rows[0]?.textContent).to.contain('Владелец');
        expect(rows[0]?.querySelector('platform-button')).to.be.null;
        expect(rows[1]?.querySelector('platform-button')).not.to.be.null;
        expect(qsa(root, '.candidate-row')).to.have.length(1);
        expect(qs(root, '.candidate-row platform-user-chip').getAttribute('user-id')).to.equal('new');
        qs(root, '.candidate-row').click();
        await waitUntil(() => qsa(root, '.member-row').length === 3);
        expect(changes).to.deep.equal([member('new')]);
        expect(qsa(root, '.candidate-row')).to.be.empty;
    });

    it('lets a member find the owner without offering changes and clears the view after revocation', async () => {
        const {el, root, bus, access} = await open('peer');
        expect(root.textContent).to.contain('Владелец');
        expect(qsa(root, 'worktracker-response-policy, .add-block, .member-row platform-button')).to.be.empty;
        access.visible = false;
        bus.dispatch('worktracker/work_queue/access_changed', {...queue, user_id: 'peer', removed: true});
        await elementUpdated(el);
        await waitUntil(() => !!root.textContent?.includes('недоступна'));
        expect(qsa(root, '.member-row, .candidate-row')).to.be.empty;
    });

    it('does not request tasks or members through a hidden deep link', async () => {
        const {root, calls} = await open('new', false);
        expect(calls).to.deep.equal(['worktracker/work_queues/list_requested']);
        expect(root.textContent).not.to.contain(queue.name);
        expect(qsa(root, 'platform-button')).to.have.length(2);
    });

    it('explains a hidden support queue alongside unrelated queues only in System', async () => {
        const bus = await bootstrapLocalizedTestBus('worktracker', {factories: [workQueuesResource]});
        const select = (company_id: string) => bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'peer', company_id}});
        select('system');
        const demo = {...queue, work_queue_id: 'demo', work_queue_slug: 'demo', name: 'Demo HITL'};
        let items = [demo];
        platformWs.request = () => Promise.resolve({items, total: items.length, limit: 100, offset: 0});
        const el = await fixture<TestEl>(html`<worktracker-queues-page></worktracker-queues-page>`);
        const root = shadow(el);
        await waitUntil(() => !!root.querySelector('.queue-row'));
        expect(qs(root, '.queue-row').textContent).to.contain('Demo HITL');
        expect(qs(root, '.access-hint').textContent).to.contain('только участники');
        select('customer');
        await elementUpdated(el);
        expect(qsa(root, '.access-hint')).to.be.empty;
        select('system');
        items = [demo, queue];
        bus.dispatch('worktracker/work_queue/access_changed', {...queue, user_id: 'peer', removed: false});
        await waitUntil(() => qsa(root, '.queue-row').length === 2);
        expect(qs(root, '[data-entry="q"]').hasAttribute('data-remote-change')).to.be.true;
        expect(qs(root, '[data-entry="demo"]').hasAttribute('data-remote-change')).to.be.false;
        expect(qsa(root, '.access-hint')).to.be.empty;
        items = [demo];
        bus.dispatch('worktracker/work_queue/access_changed', {...queue, user_id: 'peer', removed: true});
        await waitUntil(() => !!root.querySelector('[data-list-removal]'));
        expect(qs(root, '[data-list-removal]').getAttribute('role')).to.equal('status');
        expect(root.textContent).not.to.contain(queue.work_queue_slug);
        expect(qs(root, '[data-entry="demo"]').hasAttribute('data-remote-change')).to.be.false;
        items = [queue, demo];
        bus.dispatch('worktracker/work_queue/access_changed', {...queue, user_id: 'peer', removed: false});
        await waitUntil(() => !!root.querySelector('[data-entry="q"][data-remote-change]'));
        expect(root.querySelector('[data-list-removal]')).to.be.null;
    });
});
