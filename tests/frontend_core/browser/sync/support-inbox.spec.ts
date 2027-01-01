import {setViewport} from '@web/test-runner-commands';
import {isPlainRecord} from '@platform/lib/events/payload.js';
import {CoreEvents} from '@platform/lib/events/index.js';
import {platformWs, WsTransportError} from '@platform/lib/events/effects/ws.effect.js';
import {worktrackerWorkItemFactories} from '@platform/lib/events/resources/work-items.resource.js';
import {workQueueMembersListOp, workQueuesResource} from '@platform/lib/events/resources/work-queues.resource.js';
import {messagesStoreSlice, messagesResource} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import {messages, seedHistory} from './fixtures.js';
import {chatUiResource} from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import {channelsResource} from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import {syncSupportPreviewsOp, syncSupportSearchOp} from '../../../../apps/sync/ui/events/resources/support.resource.js';
import '../../../../apps/sync/ui/pages/sync-support-inbox.js';
import {workItem} from '../../helpers/work-item.js';
import {bootstrapLocalizedTestBus} from '../helpers/reset.js';
import {fixture, fixtureCleanup, html, expect, waitUntil} from '../helpers/render.js';
import { expectToolbarGeometry } from '../helpers/control-geometry.js';
import {ensureTokensLoaded, qs, shadow, type TestEl} from '../helpers/dom.js';
import {shot} from '../helpers/screenshot.js';

describe('Support queue', function () {
    this.timeout(15000);
    const original = platformWs.request;
    const fetchOriginal = window.fetch;
    const queue = {company_id: 'system', work_queue_id: 'queue', work_queue_slug: 'sync-support'};
    const company = {
        channel_id: 'chat', name: 'Поддержка', type: 'support', company_id: 'customer',
        owner_company_name: 'Студия Север', owner_company_subdomain: 'north',
        namespace: 'default', is_private: true, created_at: '2026-11-01T10:00:00Z',
        created_by_user_id: 'sender', support_requester_id: 'sender', support_requester_name: 'Ирина Белова',
        last_message_preview: 'Не тот вопрос', last_message_id: 'other', unread_count: 0,
    };
    const previews = {first: 'Не могу открыть документ', second: 'Как пригласить коллегу в проект?'};

    afterEach(() => {
        fixtureCleanup();
        platformWs.request = original;
        window.fetch = fetchOriginal;
    });

    async function mount(company_id: string, mail = false, claimed = false, confirming = false, requester = 'customer') {
        const bus = await bootstrapLocalizedTestBus('sync', {
            factories: [...worktrackerWorkItemFactories, messagesStoreSlice, messagesResource, chatUiResource, channelsResource, workQueuesResource, workQueueMembersListOp, syncSupportPreviewsOp, syncSupportSearchOp],
        });
        await ensureTokensLoaded();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'operator', name: 'Оператор', company_id}});
        const activity = {
            first: {thread_id: 't1', unread_message_id: 'latest', sent_at: '2026-03-01T10:00:00Z', reply_count: 2, unread_count: 1, mention_count: 0},
        };
        const permissions = {operator: true};
        const batches: unknown[] = [];
        const queries: unknown[] = [];
        const updates: unknown[] = [];
        const items = mail ? [{
            ...workItem('mail-task', 'Mail · c324efa1'), company_id: 'system', queue_only: true, state: 'open',
            links: [{link_kind: 'mail_thread', mailbox_binding_id: 'binding', thread_key: 'a'.repeat(64)}],
            assignment: {assignee_kind: 'queue', work_queue_id: queue.work_queue_id},
        }] : Object.keys(previews).map(id => ({
            reply_intent: confirming ? {message_id: 'incoming', sender_id: 'sender', team: false} : null,
            response: {waiting_for_customer: id === 'second', waiting_since: id === 'first' ? '2026-03-01T10:00:00Z' : null, activity_at: '2026-03-01T10:00:00Z'},
            ...workItem(id, 'Внутренний идентификатор'), company_id: 'system', queue_only: true, state: 'open',
            links: [{link_kind: 'sync_message', channel_id: company.channel_id, message_id: id, requester_user_id: requester}],
            assignment: {assignee_kind: 'queue', work_queue_id: queue.work_queue_id,
                claimed_by_user_id: claimed && id === 'first' ? 'operator' : null},
        }));
        const page = (rows: unknown[]) => Promise.resolve({items: rows, total: rows.length, limit: 30, offset: 0});
        platformWs.request = ({type, payload}) => {
            if (type === 'sync/channels/list_requested') return page(permissions.operator ? [company] : []);
            if (type === 'worktracker/work_queues/list_requested') return page(permissions.operator ? [queue] : []);
            if (type === 'worktracker/work_items/list_requested') {
                if (!permissions.operator) return page([]);
                queries.push(payload);
                if (isPlainRecord(payload) && payload.response_filter === 'closed') {
                    return page(items.map(item => ({...item, state: 'done'})));
                }
                return page(items);
            }
            if (type === 'worktracker/work_queues/members_list_requested') {
                return page(['operator', 'peer'].map(id => ({
                    work_queue_id: 'queue', member: {actor_kind: 'user', user_id: id}, role: 'member',
                })));
            }
            if (type === 'worktracker/work_items/claim_requested') {
                updates.push(payload);
                return Promise.reject(new WsTransportError('Conflict', 'conflict', null, {
                    work_item_id: 'first', claimed_by_user_id: 'peer', can_open: true, can_refresh: true,
                    updated_at: '2026-03-01T10:04:00Z',
                }));
            }
            if (type === 'worktracker/work_items/assign_requested') {
                updates.push(payload);
                return Promise.resolve(items[0]);
            }
            if (type === 'worktracker/work_items/update_requested') {
                if (!isPlainRecord(payload)) throw new Error('work item update required');
                updates.push(payload);
                const result = {...items[0], ...payload, updated_at: '2026-03-01T10:01:00Z'};
                Object.assign(items[0]!, result);
                return Promise.resolve(result);
            }
            if (type === 'worktracker/work_items/resolve_mail_requested') {
                return Promise.resolve({work_item_id: 'mail-task', mailbox_binding_id: 'binding', uid: 3});
            }
            if (type === 'sync/support/search_requested' && isPlainRecord(payload)) {
                queries.push(payload);
                const id = payload.offset === 0 ? 'first' : 'second';
                return Promise.resolve({items: payload.text === 'missing' ? [] : [{
                    root_message_id: id, channel_id: 'chat', preview: previews[id],
                    created_at: '2026-03-01T10:00:00Z', support_state: 'done',
                }], has_more: id === 'first'});
            }
            if (type === 'sync/support/previews_requested') {
                batches.push(payload);
                return Promise.resolve({previews, activity: structuredClone(activity)});
            }
            throw new Error(type);
        };
        const target = await fixture<TestEl>(html`<sync-support-inbox></sync-support-inbox>`);
        return {target, root: shadow(target), batches, bus, updates, queries, activity, items, permissions};
    }

    it('discards private previews, history and only the revoked drafts before reloading the queue', async () => {
        const {root, bus, permissions} = await mount('system');
        await waitUntil(() => !!root.querySelector('.unread'));
        for (const id of ['chat','personal']) {
            await seedHistory(id, {items:[{channel_id:id, message_id:id, contents:[], sent_at:'2026-03-01T10:00:00Z'}]});
            bus.dispatch('sync/messages_store/draft_saved', {key:id, channelId:id, callId:'', text:id, attachments:[]});
        }
        permissions.operator = false;
        bus.dispatch('worktracker/work_queue/access_changed', {...queue, user_id:'operator', removed:true});
        await waitUntil(() => !root.querySelector('article') && !messages().chat);
        await waitUntil(() => !!root.textContent?.includes('только участники'));
        expect(root.textContent).not.to.contain('@north');
        expect(messages().personal?.items).to.have.length(1);
        const drafts = messagesStoreSlice.selectors.slice(bus.getState()).drafts;
        expect(Object.keys(drafts)).to.deep.equal(['personal']);
        permissions.operator = true;
        bus.dispatch('worktracker/work_queue/access_changed', {...queue, user_id:'operator', removed:false});
        await waitUntil(() => !!root.querySelector('.unread'));
    });

    it('discards revoked access on reconnect even when the push was missed', async () => {
        const {root, bus, permissions} = await mount('system');
        await waitUntil(() => !!root.querySelector('.unread'));
        await seedHistory('chat', {items:[{channel_id:'chat', message_id:'root', contents:[], sent_at:'2026-03-01T10:00:00Z'}]});
        bus.dispatch(CoreEvents.WS_DISCONNECTED, {reason:'offline'});
        permissions.operator = false;
        bus.dispatch(CoreEvents.WS_CONNECTED, {});
        // The Sync app refreshes the complete channel list on WS_CONNECTED.
        bus.dispatch(channelsResource.events.LIST_REQUESTED, null);
        await waitUntil(() => !root.querySelector('article') && !messages().chat);
        expect(root.textContent).not.to.contain('@north');
    });

    it('distinguishes a read receipt from answering and coalesces activity for this page', async () => {
        const {root, bus, batches, activity} = await mount('system');
        await waitUntil(() => !!root.querySelector('.unread'));
        expect(root.querySelectorAll('.unread')).to.have.length(1);
        expect(root.querySelector('.unread')?.textContent).to.contain('Не прочитано');
        const visits: unknown[] = [];
        const stop = bus.subscribeType(CoreEvents.ROUTER_NAVIGATE_REQUESTED, event => visits.push(event.payload));
        try {
            const action = root.querySelector<HTMLElement>('article .reply')!;
            expect(action.getAttribute('aria-label')).to.equal('К новому ответу');
            action.click();
            await waitUntil(() => !!visits.length);
            expect(JSON.stringify(visits)).to.contain('?message=latest');
        } finally {
            stop();
        }
        activity.first.mention_count = 1;
        bus.dispatch('sync/messages_store/thread_changed', {thread_id: 't1', channel_id: 'chat'});
        await waitUntil(() => root.querySelector('.unread')?.textContent?.includes('Вас упомянули') === true);
        expect(root.querySelector('article .reply')?.getAttribute('aria-label')).to.equal('К вашему упоминанию');
        activity.first.mention_count = activity.first.unread_count = 0;
        for (const id of ['other', 'chat', 'chat']) {
            bus.dispatch('sync/messages_store/thread_changed', {thread_id: 't1', channel_id: id});
        }
        await waitUntil(() => !root.querySelector('.unread'));
        expect(root.querySelector('article .status')?.textContent).to.contain('Ждёт ответа');
        expect(batches).to.have.length(3);
        expect(root.querySelector('article .reply')?.getAttribute('aria-label')).to.equal('В чат');
    });

    it('shows the winner and a safe route after a concurrent claim, then clears both on workspace change', async () => {
        const {root, bus, updates} = await mount('system');
        await waitUntil(() => !!root.querySelector('.claim'));
        root.querySelector<HTMLElement>('.claim')!.click();
        await waitUntil(() => !!root.querySelector('.claim-notice platform-user-chip'));
        expect(updates).to.deep.equal([{work_item_id: 'first'}]);
        expect(root.querySelector('.claim-notice')?.textContent).to.contain('@north');
        expect(root.querySelector('.claim-notice platform-user-chip')?.getAttribute('user-id')).to.equal('peer');
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id:'other', company_id:'customer'}});
        await waitUntil(() => !root.querySelector('article'));
        expect(root.querySelector('.claim-notice,.handoff,.unread')).to.be.null;
        expect(root.textContent).not.to.contain('@north');
    });

    it('keeps the author out of the claim and handoff controls even for a member of the team', async () => {
        const {root} = await mount('system', false, false, false, 'operator');
        await waitUntil(() => !!root.querySelector('.own-question'));
        expect(root.querySelector('.claim,.handoff,.resolve,.notes')).to.be.null;
        expect(root.querySelector('.reply')).to.exist;
    });

    it('links an operator task after preview, without copying either text or making a reverse link', async () => {
        const {root, updates} = await mount('system', false, true);
        const requests: string[] = [];
        window.fetch = async (input, init) => {
            const url = new URL(input instanceof Request ? input.url : String(input), location.href);
            if (url.pathname !== '/worktracker/api/v1/work-items') return fetchOriginal(input, init);
            requests.push(url.search);
            const task = {...workItem('wi_engineer', 'Проверить импорт'), company_id: 'system',
                created_by: {actor_kind: 'user', user_id: 'operator'}, created_at: '2026-03-01T10:00:00Z', state: 'open'};
            return Response.json({items: [task], limit: Number(url.searchParams.get('limit')), offset: 0, total: 1});
        };
        const toggle = () => root.querySelector<HTMLElement>('article platform-button.link-task');
        await waitUntil(() => !!toggle(), 'linked task picker');
        expect(root.querySelectorAll('article platform-button.link-task')).to.have.length(1);
        toggle()!.click();
        const picker = () => root.querySelector('platform-work-item-picker')?.shadowRoot;
        await waitUntil(() => !!picker()?.querySelector('platform-work-item-row'), 'created tasks');
        picker()!.querySelector('platform-work-item-row')!.dispatchEvent(new CustomEvent('work-item-open'));
        await waitUntil(() => !!picker()?.querySelector('[snapshot]') || !!picker()?.textContent?.includes('Только операторы'), 'explicit confirmation');
        expect(updates).to.deep.equal([]);
        picker()!.querySelector<HTMLElement>('nav platform-button')!.click();
        await waitUntil(() => updates.length === 1, 'linked once');
        expect(requests).to.have.length(2);
        expect(requests.every(url => url.includes('created_by_me=true'))).to.be.true;
        expect(updates).to.deep.equal([{work_item_id: 'first', links: [
            {link_kind: 'sync_message', channel_id: 'chat', message_id: 'first', requester_user_id: 'customer'},
            {link_kind: 'work_item', work_item_id: 'wi_engineer'},
        ]}]);
        await waitUntil(() => !!root.textContent?.includes('Убрать связь'), 'can unlink');
    });

    it('confirms the destination and new owner before handoff and can keep the claim', async () => {
        const {root, updates} = await mount('system', false, true);
        for (const action of ['.keep','.confirm-transfer']) {
            await waitUntil(() => !!root.querySelector('.handoff') && !root.querySelector('.confirm'));
            root.querySelector<HTMLElement>('.handoff')!.click();
            await waitUntil(() => !!root.querySelector('.peer'));
            root.querySelector<HTMLElement>('.peer')!.click();
            await waitUntil(() => !!root.querySelector('.confirm'));
            const confirmation = root.querySelector('.confirm')!;
            expect(confirmation.textContent).to.contain('@north');
            expect(confirmation.textContent).to.contain(previews.first);
            expect(confirmation.querySelector('platform-user-chip')?.getAttribute('user-id')).to.equal('peer');
            expect(updates).to.have.length(0);
            confirmation.querySelector<HTMLElement>(action)!.click();
        }
        await waitUntil(() => updates.length === 1);
        expect(updates[0]).to.deep.include({work_item_id: 'first', assignment: {
            assignee_kind:'queue', work_queue_id:'queue', claimed_by_user_id:'peer',
        }});
    });

    it('allows reading but prevents a second decision during delivery', async () => {
        const {root} = await mount('system', false, true, true);
        await waitUntil(() => root.querySelectorAll('article .confirming').length === 2);
        expect(root.querySelectorAll('.claim,.release,.handoff,.resolve,.link-task')).to.have.length(0);
        expect(root.querySelectorAll('.reply')).to.have.length(2);
    });

    it('applies the selected view on the server and removes mutation controls from closed questions', async () => {
        const {root, queries} = await mount('system');
        const click = async (name: string) => {
            root.querySelector<HTMLElement>('.filters .toggle')!.click();
            await waitUntil(() => !!root.querySelector('.filters .extra'));
            const button = [...root.querySelectorAll<HTMLElement>('.filters platform-button')]
                .find(node => node.textContent?.trim() === name);
            expect(!!button, name).to.be.true;
            button!.click();
        };
        await waitUntil(() => !!root.querySelector('.claim'));
        await click('Ждут ответа');
        await waitUntil(() => root.querySelectorAll('article').length === 1);
        const filter = root.querySelector('.filters .current')!;
        expectToolbarGeometry(Array.from(root.querySelectorAll('.desk > header > platform-button'),
            item => qs(shadow(item), 'button')));
        expectToolbarGeometry(Array.from(root.querySelectorAll('.filters > platform-button'),
            item => qs(shadow(item), 'button')));
        expect(filter.textContent).to.contain('Ждут ответа');
        expect(filter.getAttribute('aria-label')).to.include('Все открытые вопросы');
        expect(shadow(filter).querySelector('slot')).not.to.equal(null);
        expect(queries.at(-1)).to.include({response_filter: 'waiting', offset: 0, exclude_terminal: true});
        expect(root.querySelector('article')?.getAttribute('data-message')).to.equal('first');
        await click('Ждём клиента');
        await waitUntil(() => root.querySelector('article')?.getAttribute('data-message') === 'second');
        expect(queries.at(-1)).to.include({response_filter: 'customer'});
        await click('С ответом');
        await waitUntil(() => !root.querySelector('article'));
        expect(queries.at(-1)).to.include({response_filter: 'answered'});
        await click('Закрытые');
        await waitUntil(() => root.querySelectorAll('article').length === 2 && !root.querySelector('.claim'));
        expect(queries.at(-1)).to.include({response_filter: 'closed', offset: 0});
        expect(root.querySelectorAll('.claim,.release,.handoff,.resolve,.link-task')).to.have.length(0);
        expect(root.querySelectorAll('.reply')).to.have.length(2);
        await click('Просрочены');
        await waitUntil(() => !!root.textContent?.includes('Все открытые вопросы'));
        expect(queries.at(-1)).to.include({response_filter: 'overdue'});
    });

    it('opens a registered email with Mail and never requests a Sync preview', async () => {
        const {root, bus, batches} = await mount('system', true);
        await waitUntil(() => !!root.querySelector('article .reply'), 'mail card');
        const opened: unknown[] = [];
        const stop = bus.subscribeType('mail/session/open_from_notification', event => opened.push(event.payload));
        try {
            root.querySelector<HTMLElement>('.reply')!.click();
            await waitUntil(() => opened.length > 0, 'mail open');
            expect(opened).to.deep.equal([{mailbox_binding_id: 'binding', uid: '3'}]);
            expect(batches).to.deep.equal([]);
        } finally {
            stop();
        }
    });

    for (const change of ['reorder', 'remove', 'empty']) {
        it(`restores keyboard focus when navigating back after a queue change (${change})`, async () => {
            const {target,root,items,batches,bus} = await mount('system');
            await waitUntil(() => !!root.querySelector('[data-message=first] .reply') && batches.length > 0);
            const open = root.querySelector<HTMLElement>('[data-message=first] .reply')!;
            open.focus();
            expect(root.activeElement).to.equal(open);
            open.click();
            const saved = () => chatUiResource.selectors.slice(bus.getState()).inboxPosition;
            await waitUntil(() => saved()?.message === 'first', 'retained position');
            target.remove();
            if (change === 'empty') items.splice(0);
            else if (change === 'remove') items.shift();
            else items.reverse();
            const next = await fixture<TestEl>(html`<sync-support-inbox></sync-support-inbox>`);
            const inbox = shadow(next);
            await waitUntil(() => !saved(), 'position consumed');
            if (change === 'empty') {
                await waitUntil(() => inbox.activeElement?.localName === 'platform-modal-search-field', 'focus on search');
                expect(inbox.querySelector('article')).to.be.null;
                return;
            }
            const expected = change === 'remove' ? 'second' : 'first';
            await waitUntil(() => inbox.querySelector('article')?.dataset.message === 'second');
            await waitUntil(() => inbox.activeElement?.closest('article')?.dataset.message === expected, 'focus on reply');
            expect(inbox.activeElement?.classList.contains('reply')).to.equal(true);
            expect(shadow(inbox.activeElement!).activeElement?.localName).to.equal('button');
        });
    }

    it('labels two questions from the same chat and fetches exactly one preview batch at phone width', async () => {
        await setViewport({width: 390, height: 844});
        const {target, root, batches} = await mount('system');
        const cards = () => Array.from(root.querySelectorAll('article'));
        await waitUntil(() => cards().length === 2 && batches.length > 0, 'questions on page');
        const bounds = target.getBoundingClientRect();
        const cardBox = cards()[0]!.getBoundingClientRect();
        expect(cardBox.left - bounds.left).to.be.at.least(12);
        expect(bounds.right - cardBox.right).to.be.at.least(12);
        expect(target.scrollWidth).to.be.at.most(target.clientWidth + 1);
        for (const [index, title] of Object.values(previews).entries()) {
            const card = cards()[index]!;
            expect(card.querySelector('h2')?.textContent).to.contain('Студия Север · @north · Ирина Белова');
            expect(card.querySelector('.audience')?.textContent).to.equal('Личный вопрос');
            const row = card.querySelector('platform-work-item-row')!;
            await waitUntil(() => shadow(row).textContent?.includes(title) === true, 'root preview');
            expect(shadow(row).textContent).not.to.contain(company.last_message_preview);
            expect(card.scrollWidth).to.be.at.most(card.clientWidth + 1);
        }
        expect(cards()[0]?.textContent).to.contain('Ждёт ответа');
        expect(cards()[1]?.textContent).to.contain('Ждём клиента');
        expect(batches).to.deep.equal([{message_ids: ['first', 'second']}]);
        await shot(target, '/tmp/sync-support-operator-phone.png');
    });

    it('searches beyond the visible queue and returns to the previous view without a stale hit', async () => {
        const {root, queries} = await mount('system');
        await waitUntil(() => !!root.querySelector('article'));
        const field = root.querySelector('.find platform-modal-search-field')!;
        const type = (value: string) => field.dispatchEvent(new CustomEvent('change', {detail: {value}}));
        type('  @north  ');
        await waitUntil(() => !!root.querySelector('.match')?.textContent?.includes(previews.first));
        expect(queries.at(-1)).to.deep.equal({scope: 'desk', text: '@north', limit: 30, offset: 0});
        expect(root.querySelector('.match')?.textContent).to.contain('Решён');
        expect(root.querySelector('.claim')).to.be.null;
        root.querySelector<HTMLElement>('.more')!.click();
        await waitUntil(() => !!root.querySelector('.match')?.textContent?.includes(previews.second));
        expect(queries.at(-1)).to.include({offset: 30});
        type('missing');
        await waitUntil(() => !!root.textContent?.includes('В этой выборке вопросов нет'));
        type('x'.repeat(161));
        await waitUntil(() => !!root.textContent?.includes('160'));
        type('again');
        root.querySelector<HTMLElement>('.clear-search')!.click();
        await waitUntil(() => !!root.querySelector('.claim'));
        expect(root.querySelector('.match')).to.be.null;
    });

    it('does not open a cached System queue under a customer company', async () => {
        const {root, batches} = await mount('customer');
        await waitUntil(() => root.textContent?.includes('назначенным операторам') === true, 'not an operator');
        expect(root.textContent).not.to.contain('имя владельца');
        expect(root.querySelectorAll('article')).to.have.length(0);
        expect(batches).to.have.length(0);
    });
});
