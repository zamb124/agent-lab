import { syncSupportConfirmOp } from '../../../../apps/sync/ui/events/resources/support.resource.js';
import { messageLane } from '../../../../apps/sync/ui/_helpers/message-actions.js';
import { channelMarkReadOp, channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import type { SyncCallUiSlice } from '../../../../apps/sync/ui/events/sync.types.js';
import { elementUpdated, expect, waitUntil } from '../helpers/render.js';
import { qs, shadow } from '../helpers/dom.js';
import { useChannel } from './channel-fixture.js';
import { messages, seedHistory } from './fixtures.js';

describe('Sync conversation and meeting', () => {
    const channelId = 'room';
    const fixture = useChannel({channelId, failure: 'offline', pending: 'read', unread: 1, messages: [{
        channel_id: channelId, message_id: 'seen', sender: {user_id: 'other'}, contents: [],
        sent_at: '2026-11-28T13:00:00Z',
    }]});

    it('refreshes only affected questions on replay, read and deletion, ignoring stale snapshots', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'me', company_id: 'acme', name: 'Me'}});
        await fixture.mount();
        await waitUntil(() => fixture.requests.includes('sync/channels/mark_read_requested'));
        fixture.confirm();
        const roots = ['one','two'].map(key => ({
            channel_id: channelId, message_id: key, support_thread_id: 't-' + key, sender: {user_id: 'me'},
            sent_at: '2026-11-28T11:00:00Z', contents: [],
        }));
        await seedHistory(channelId, {items: roots});
        const reply = {thread_id: 't-one', channel_id: channelId, message_id: 'reply-1',
            sender: {user_id: 'me'}, sent_at: '2026-11-28T12:00:00Z', contents: []};
        const read = {thread_id: 't-one', sent_at: reply.sent_at, reply_count: 1,
            unread_count: 0, mention_count: 0, unread_message_id: null};
        const unread = {...read, reply_count: 2, unread_count: 1, mention_count: 1, unread_message_id: 'reply-2'};
        const batches: unknown[] = [];
        const transport = platformWs.request;
        let release!: () => void;
        const pending = new Promise<void>(resolve => { release = resolve; });
        platformWs.request = async command => {
            if (command.type !== 'sync/support/previews_requested') return transport(command);
            batches.push(command.payload);
            const index = batches.length;
            if (index === 2) await pending;
            return {previews: {}, activity: index === 4 ? {} : {one: index === 2 ? unread : read}};
        };
        const items = () => messages()[channelId]?.items;
        const first = () => items()?.find(row => row.message_id === 'one')?.thread_activity;
        bus.dispatch('sync/message/created', reply);
        bus.dispatch('sync/message/created', reply);
        await waitUntil(() => !!first());
        expect(first()).to.deep.equal(read);
        expect(batches).to.deep.equal([{message_ids: ['one']}]);
        const incoming = {...reply, message_id: 'reply-2', sender: {user_id: 'other'}, mentioned_user_ids: ['me']};
        bus.dispatch('sync/message/created', incoming);
        bus.dispatch('sync/message/updated', incoming);
        await waitUntil(() => batches.length === 2);
        bus.dispatch('sync/channel/read_updated', {channel_id: channelId, thread_id: 't-one', reader_user_id: 'me',
            message_id: 'reply-2', read_at: incoming.sent_at});
        bus.dispatch('sync/message/deleted', {channel_id: channelId, thread_id: 't-one', message_id: 'reply-2'});
        release();
        await waitUntil(() => batches.length === 3);
        expect(first()).to.deep.equal(read);
        expect(items()?.find(row => row.message_id === 'two')?.thread_activity).to.be.undefined;
        bus.dispatch('sync/message/deleted', {channel_id: channelId, thread_id: 't-one', message_id: 'reply-1'});
        await waitUntil(() => first() === null);
        expect(batches).to.have.length(4);
    });

    it('keeps the last known count on failure and lets the reader retry just the affected thread', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'me', company_id: 'acme', name: 'Me'}});
        const {root, list} = await fixture.mount();
        await waitUntil(() => fixture.requests.includes('sync/channels/mark_read_requested'));
        fixture.confirm();
        const summary = {thread_id: 'ticket', sent_at: '2026-11-28T12:00:00Z', reply_count: 1,
            unread_count: 0, mention_count: 0, unread_message_id: null};
        await seedHistory(channelId, {items: [{channel_id: channelId, sender: {user_id: 'me'}, message_id: 'first',
            sent_at: summary.sent_at, support_thread_id: 'ticket', thread_activity: summary, contents: []}]});
        const transport = platformWs.request;
        const batches: unknown[] = [];
        platformWs.request = async command => {
            if (command.type !== 'sync/support/previews_requested') return transport(command);
            batches.push(command.payload);
            if (batches.length === 1) throw new WsTransportError('offline', 'unavailable');
            return {previews: {}, activity: {first: {...summary, reply_count: 2, unread_count: 1, unread_message_id: 'new'}}};
        };
        bus.dispatch('sync/messages_store/thread_changed', {channel_id: channelId, thread_id: 'ticket'});
        await waitUntil(() => !!root.querySelector('.activity-error'));
        const bubble = () => shadow(qs(shadow(list), 'sync-message-bubble'));
        expect(qs(bubble(), '.reply-title').textContent).to.contain('1 reply');
        qs(root, '.activity-error platform-button').click();
        await waitUntil(() => !!bubble().querySelector('.new-reply'));
        expect(qs(bubble(), '.reply-title').textContent).to.contain('2 replies');
        expect(root.querySelector('.activity-error')).to.equal(null);
        expect(batches).to.deep.equal([{message_ids: ['first']}, {message_ids: ['first']}]);
    });

    it('keeps a discussion link through duplicate events, edits and stale history without changing other roots', async () => {
        const channel = 'discussion';
        const bus = getPlatformBus();
        const first = {channel_id: channel, message_id: 'first', sent_at: '2026-11-28T12:00:00Z',
            sender: {user_id: 'peer'}, contents: [], reply_thread_id: null};
        const items = [first, {...first, message_id: 'second'}];
        await seedHistory(channel, {items});
        const link = {channel_id: channel, root_message_id: 'first', thread_id: 'branch'};
        bus.dispatch('sync/thread/created', link);
        bus.dispatch('sync/thread/created', link);
        await waitUntil(() => messages()[channel]?.items[0]?.reply_thread_id === 'branch');
        bus.dispatch('sync/message/updated', first);
        await seedHistory(channel, {items});
        expect(messages()[channel]?.items.map(row => row.reply_thread_id)).to.deep.equal(['branch', null]);
        expect(messages()[channel]?.items[0]?.support_thread_id).to.equal(undefined);
    });

    it('keeps the newest question state when events arrive before the root or a stale history snapshot', async () => {
        const bus = getPlatformBus();
        const channel = 'early';
        const question = {channel_id: channel, message_id: 'ticket', support_thread_id: 'ticket',
            sender: {user_id: 'customer'}, sent_at: '2026-11-28T12:00:00Z', contents: []};
        const status = {channel_id: channel, message_id: 'ticket', support_thread_id: 'ticket', support_state: 'done', support_updated_at: '2026-11-28T16:00:00Z'};
        await seedHistory(channel, {items: []});
        bus.dispatch('sync/message/support_changed', status);
        bus.dispatch('sync/message/support_changed', {...status, support_state: 'open', support_updated_at: '2026-11-28T15:00:00Z'});
        bus.dispatch('sync/message/created', question);
        await waitUntil(() => messages()[channel]?.items[0]?.support_state === 'done');
        expect(messages()[channel]?.earlySupport).to.have.length(0);
        await seedHistory(channel, {items: [{...question, support_state: 'open', support_updated_at: '2026-11-28T12:05:00Z'}]});
        expect(messages()[channel]?.items[0]?.support_state).to.equal('done');
        expect(messages()[channel]?.items[0]?.support_thread_id).to.equal('ticket');
    });

    it('closes the right question from the confirmation receipt even before push and ignores an older update', async () => {
        const channel = 'confirmation';
        const bus = getPlatformBus();
        const root = {channel_id:channel, message_id:'question', support_thread_id:'topic',
            sender:{user_id:'anna'}, sent_at:'2026-03-01T10:00:00Z', contents:[], support_state:'open'};
        await seedHistory(channel, {items:[root, {...root,message_id:'second',support_thread_id:'other'}]});
        const result = {channel_id:channel, message_id:'question', support_thread_id:'topic',
            support_state:'done', support_updated_at:'2026-03-01T12:00:00Z'};
        bus.dispatch(syncSupportConfirmOp.events.SUCCEEDED, {result});
        await waitUntil(() => messages()[channel]?.items[0]?.support_state === 'done');
        bus.dispatch('sync/message/support_changed', {...result, support_state:'open', support_updated_at:'2026-03-01T11:00:00Z'});
        bus.dispatch('sync/message/support_changed', {...result, message_id:'second', support_thread_id:'other',support_state:'in_progress'});
        await waitUntil(() => messages()[channel]?.items[1]?.support_state === 'in_progress');
        expect(messages()[channel]?.items[0]?.support_state).to.equal('done');
    });

    it('retains the original thread address but never restores a withdrawn root on stale edits or history', async () => {
        const bus = getPlatformBus();
        const channel = 'manual';
        const question = {channel_id: channel, message_id: 'ticket', can_register_question: true, support_thread_id: null,
            sender: {user_id: 'customer'}, sent_at: '2026-11-28T12:00:00Z', contents: [{type: 'text/plain', data: {body: 'secret'}}]};
        await seedHistory(channel, {items: [question]});
        bus.dispatch('sync/message/support_changed', {channel_id: channel, message_id: 'ticket',
            support_thread_id: 'preserved', support_state: 'open', support_updated_at: '2026-11-28T16:00:00Z'});
        const root = () => messages()[channel]?.items[0];
        await waitUntil(() => root()?.support_thread_id === 'preserved');
        expect(root()?.can_register_question).to.equal(false);
        const lane = () => messageLane(messages()[channel], 'preserved');
        expect(lane().map(row => row.message_id)).to.deep.equal(['ticket']);
        expect(messageLane(messages()[channel], 'another')).to.deep.equal([]);
        bus.dispatch('sync/message/deleted', {channel_id: channel, message_id: 'ticket', anchor_thread_id: 'preserved'});
        await waitUntil(() => !!root()?.thread_anchor);
        bus.dispatch('sync/message/updated', question);
        await seedHistory(channel, {items: [question]});
        expect(root()?.thread_anchor).to.equal(true);
        expect(lane()[0]?.thread_anchor).to.equal(true);
        expect(root()?.contents).to.deep.equal([]);
        expect(root()?.support_thread_id).to.equal('preserved');
        expect(JSON.stringify(root())).not.to.include('secret');
    });

    it('updates the correct support root and ignores late status and edit events', async () => {
        const bus = getPlatformBus();
        const channel = 'support';
        const question = {channel_id: channel, message_id: 'root', support_thread_id: 'root',
            sender: {user_id: 'customer'}, sent_at: '2026-11-28T12:00:00Z', contents: []};
        await seedHistory(channel, {items: [question, {...question, message_id: 'other', support_thread_id: 'other'}]});
        const emit = (support_state: string, support_updated_at: string) => bus.dispatch(
            'sync/message/support_changed', {channel_id: channel, message_id: 'root', support_thread_id: 'root', support_state, support_updated_at},
        );
        emit('in_progress', '2026-11-28T13:00:00Z');
        await waitUntil(() => messages()[channel]?.items[0]?.support_state === 'in_progress');
        emit('done', '2026-11-28T14:00:00Z');
        emit('open', '2026-11-28T12:00:00Z');
        bus.dispatch('sync/message/updated', {...question, support_state: 'open', support_updated_at: null,
            edited_at: '2026-11-28T14:05:00Z'});
        await waitUntil(() => messages()[channel]?.items[0]?.edited_at === '2026-11-28T14:05:00Z');
        expect(messages()[channel]?.items[0]?.support_state).to.equal('done');
        expect(messages()[channel]?.items[1]?.support_state).to.equal(undefined);
    });

    it('offers help and an empty calendar draft without calling or adding the whole company', async () => {
        const {root} = await fixture.mount();
        await waitUntil(() => fixture.requests.includes('sync/channels/mark_read_requested'));
        fixture.confirm();
        getPlatformBus().dispatch('sync/channels/list_loaded', {
            items: [{...fixture.channel, type: 'support', company_id: 'beta', owner_company_name: 'West',
                owner_company_subdomain: 'west', support_requester_id: 'guest', support_requester_name: 'Sam'}],
            total: 1, limit: 50, offset: 0,
        });
        const header = qs(root, 'sync-chat-header');
        const controls = shadow(header);
        await waitUntil(() => controls.textContent?.includes('@west') === true);
        expect(qs(controls, '.avatar.pastel-initials').textContent?.trim()).to.equal('WE');
        expect(controls.querySelector('.icon-btn.accent')).to.equal(null);
        qs(controls, '.overflow-anchor > button').click();
        await elementUpdated(header);
        for (const action of ['guide', 'assistant', 'meeting']) {
            expect(controls.querySelector(`[data-action="${action}"]`)).to.exist;
        }
        expect(controls.querySelector('[data-action="members"]')).to.equal(null);
        const guide = () => qs(controls, 'a[data-action="guide"]');
        expect(guide().getAttribute('target')).to.equal('_blank');
        expect(guide().getAttribute('rel')).to.contain('noreferrer');
        const host = header as HTMLElement & {supportSource: string};
        for (const [source, path] of [
            ['', 'sync/support-channel-platform-team-reply'],
            ['wiki', 'wiki'],
            ['documents', 'office'],
            ['wiki/../../secret?from=abc', 'sync/support-channel-platform-team-reply'],
        ] as const) {
            host.supportSource = source;
            await elementUpdated(header);
            expect(guide().getAttribute('href')).to.equal(`${location.origin}/documentation/en/scenarios/${path}/`);
        }
        expect(controls.textContent).to.contain('Sam');
        expect(fixture.requests.some(type => type.startsWith('sync/calls/'))).to.equal(false);
    });

    it('only opens a requested thread in its current channel and keeps a newer selection on a late reply', async () => {
        const {root} = await fixture.mount();
        await waitUntil(() => fixture.requests.includes('sync/channels/mark_read_requested'));
        fixture.confirm();
        const bus = getPlatformBus();
        const drawer = qs(root, 'sync-thread-drawer');
        const other = {thread_id: 'external', channel_id: 'elsewhere', root_message_id: 'other'};
        const current = {thread_id: 'local', channel_id: channelId, root_message_id: 'seen'};
        bus.dispatch('sync/thread/created', current);
        await elementUpdated(drawer);
        expect(drawer.hasAttribute('open')).to.equal(false);
        const transport = platformWs.request;
        const submitted: unknown[] = [];
        platformWs.request = async command => {
            if (command.type !== 'sync/threads/create_requested') return transport(command);
            submitted.push(command.payload);
            return current;
        };
        const list = shadow(qs(root, '.body-main sync-message-list'));
        const bubble = shadow(qs(list, 'sync-message-bubble[data-id="seen"]'));
        await waitUntil(() => !!bubble.querySelector('.question-replies[data-remote-change]'));
        expect(qs(bubble, '.question-replies').textContent?.trim()).not.to.equal('');
        qs(bubble, '.row').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true}));
        const menu = shadow(qs(root, 'sync-message-context-menu'));
        await waitUntil(() => !!menu.querySelector('platform-menu'));
        qs(shadow(qs(menu, 'platform-menu')), '[data-menu-item="thread"]').click();
        await waitUntil(() => drawer.hasAttribute('open'));
        expect(submitted).to.deep.equal([]);
        await waitUntil(() => fixture.requests.includes('sync/messages/list_thread_requested'));
        bus.dispatch('sync/threads/created', {item: other});
        await elementUpdated(drawer);
        expect(qs(shadow(drawer), 'sync-message-list')).to.have.property('threadId', 'local');
        bus.dispatch('sync/channels/channel_selected', {channelId: 'new'});
        bus.dispatch('sync/threads/created', {item: current});
        await waitUntil(() => !drawer.hasAttribute('open'));
        expect(fixture.requests.filter(name => name === 'sync/messages/list_thread_requested')).to.have.length(1);
    });

    it('only changes pins in the intended channel and keeps the support identity and audience', async () => {
        await fixture.mount();
        await waitUntil(() => fixture.requests.includes('sync/channels/mark_read_requested'));
        fixture.confirm();
        const bus = getPlatformBus();
        const current = () => channelsResource.selectors.slice(bus.getState()).items[0]!;
        const support = {...fixture.channel, type: 'support', company_id: 'beta', owner_company_name: 'West',
            owner_company_subdomain: 'west', support_requester_id: 'guest', support_requester_name: 'Sam',
            notifications_muted: true, pinned_message_ids: []};
        bus.dispatch('sync/channels/list_loaded', {items: [support], total: 1, limit: 50, offset: 0});
        bus.dispatch('sync/channel/pins_changed', {channel_id: 'other', pinned_message_ids: ['wrong']});
        expect(current().pinned_message_ids).to.deep.equal([]);
        bus.dispatch('sync/channel/pins_changed', {channel_id: channelId, pinned_message_ids: ['first']});
        expect(current().pinned_message_ids).to.deep.equal(['first']);
        bus.dispatch('sync/messages_pin/succeeded', {result: {...support, notifications_muted: false,
            owner_company_name: 'Old name', pinned_message_ids: ['second']}});
        expect(current().pinned_message_ids).to.deep.equal(['second']);
        expect(current().owner_company_name).to.equal('West');
        expect(current().notifications_muted).to.equal(true);
        expect(current().support_requester_name).to.equal('Sam');
    });

    it('joins an existing call once and the keyboard control restores the same session', async () => {
        const {root} = await fixture.mount();
        const bus = getPlatformBus();
        const call = {call_id: 'started', channel_id: channelId, created_by_user_id: 'member'};
        const state = () => bus.getState().syncCallUi as SyncCallUiSlice;
        await waitUntil(() => fixture.requests.includes('sync/channels/mark_read_requested'));
        fixture.confirm();
        bus.dispatch('sync/channels/list_loaded', {
            items: [{...fixture.channel, active_call_id: call.call_id}], total: 1, limit: 50, offset: 0,
        });
        const header = qs(root, 'sync-chat-header');
        await elementUpdated(header);
        const controls = shadow(header);
        const requests: unknown[] = [];
        platformWs.request = async ({type, payload}) => {
            requests.push({type, payload});
            return call;
        };
        const join = qs(controls, '.icon-btn.accent');
        expect(join.getAttribute('aria-label')).to.equal('Call in progress — join');
        expect(qs(join, 'platform-icon').getAttribute('name')).to.equal('videocam');
        join.click();
        join.click();
        await waitUntil(() => state().activeCall?.call_id === call.call_id);
        bus.dispatch('sync/call_ui/media_route_set', {...call, route: 'direct'});
        bus.dispatch('sync/call_ui/overlay_minimized', {});
        await elementUpdated(header);
        const resume = qs(controls, 'button.resume');
        resume.focus();
        expect(controls.activeElement).to.equal(resume);
        expect(qs(shadow(qs(controls, 'sync-call-route')), 'button').dataset.route).to.equal('direct');
        resume.click();
        expect(state().overlayMinimized).to.equal(false);
        expect(state().activeCall?.call_id).to.equal(call.call_id);
        expect(requests).to.deep.equal([{type: 'sync/calls/accept_requested', payload: {call_id: call.call_id}}]);
    });

    it('counts only addressed unread messages and keeps the latest root preview through replays', async () => {
        const bus = getPlatformBus();
        const current = () => channelsResource.selectors.slice(bus.getState()).items[0]!;
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'me', company_id: 'acme', name: 'Me'}});
        bus.dispatch('sync/channels/list_loaded', {
            items: [{...fixture.channel, unread_count: 0}], total: 1, limit: 50, offset: 0,
        });
        const source = {
            channel_id: channelId, sender: {user_id: 'other'}, local_id: 'other-device',
            message_id: 'a', sent_at: '2026-11-28T15:00:00Z', preview: 'Первое',
            contents: [], mentioned_user_ids: ['somebody'],
        };
        bus.dispatch('sync/message/created', source);
        await waitUntil(() => current()?.last_message_id === 'a');
        expect(current().unread_count).to.equal(1);
        expect(current().mention_unread_count).to.equal(0);
        const second = {...source, message_id: 'b', preview: 'Второе', mentioned_user_ids: ['me']};
        bus.dispatch('sync/message/created', second);
        bus.dispatch('sync/message/created', second);
        bus.dispatch('sync/message/created', source);
        bus.dispatch('sync/message/created', {...source, thread_id: 'thread', message_id: 'c'});
        bus.dispatch('sync/message/updated', {...second, preview: 'Правка'});
        bus.dispatch('sync/message/updated', {...source, preview: 'Старая версия'});
        await waitUntil(() => current().last_message_preview === 'Правка');
        expect(current().unread_count).to.equal(2);
        expect(current().mention_unread_count).to.equal(1);
        bus.dispatch('sync/message/created', {...source, sender: {user_id: 'me'}, message_id: 'z', local_id: null});
        await waitUntil(() => current().last_message_id === 'z');
        expect(current().unread_count).to.equal(2);
        bus.dispatch('sync/channel/read_updated', {
            channel_id: channelId, message_id: 'z', reader_user_id: 'me', read_at: source.sent_at,
        });
        await waitUntil(() => current().last_read_message_id === 'z');
        expect(current().unread_count).to.equal(0);
        expect(current().mention_unread_count).to.equal(0);
    });

    it('keeps new arrivals unread behind the call and ignores a delayed acknowledgement of the older row', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'me', company_id: 'acme', name: 'Me'}});
        const current = () => channelsResource.selectors.slice(bus.getState()).items[0]!;
        const {list} = await fixture.mount();
        await waitUntil(() => fixture.requests.includes('sync/channels/mark_read_requested'));
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'call', channel_id: channelId});
        await elementUpdated(list);
        const row = {
            channel_id: channelId, sender: {user_id: 'peer'}, message_id: 'second', contents: [],
            sent_at: '2026-11-28T15:00:00Z', preview: 'Inbox', mentioned_user_ids: ['me'],
        };
        bus.dispatch('sync/message/created', row);
        await waitUntil(() => current().last_message_id === 'second');
        fixture.confirm();
        await waitUntil(() => !channelMarkReadOp.selectors.busy(bus.getState()));
        expect(current().unread_count).to.equal(2);
        expect(current().mention_unread_count).to.equal(1);
        const requests: unknown[] = [];
        platformWs.request = async ({type, payload}) => {
            if (type !== 'sync/channels/mark_read_requested') throw new Error(type);
            requests.push(payload);
            return {};
        };
        await elementUpdated(list);
        expect(fixture.requests.filter(t => t === 'sync/channels/mark_read_requested')).to.have.length(1);
        bus.dispatch('sync/call_ui/overlay_closed', {});
        await waitUntil(() => current().unread_count === 0);
        expect(current().last_read_message_id).to.equal('second');
        expect(current().mention_unread_count).to.equal(0);
        expect(requests).to.deep.equal([{channel_id: channelId, through_message_id: 'second'}]);
    });

    it('acknowledges only the newest committed row after a hidden burst, once the timeline is visible', async () => {
        const bus = getPlatformBus();
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'me', company_id: 'acme', name: 'Me'}});
        const current = () => channelsResource.selectors.slice(bus.getState()).items[0]!;
        const {stage, list} = await fixture.mount();
        await waitUntil(() => fixture.requests.includes('sync/channels/mark_read_requested'));
        stage.style.display = 'none';
        const seen: unknown[] = [];
        platformWs.request = async ({type, payload}) => {
            if (type !== 'sync/channels/mark_read_requested') throw new Error(type);
            seen.push(payload);
            return {};
        };
        for (const id of ['new-a', 'new-b', 'new-b', 'new-c']) {
            bus.dispatch('sync/message/created', {
                channel_id: channelId, sender: {user_id: 'peer'}, message_id: id, contents: [],
                sent_at: '2026-11-28T15:00:00Z', preview: id, mentioned_user_ids: [],
            });
        }
        fixture.confirm();
        await waitUntil(() => !channelMarkReadOp.selectors.busy(bus.getState()));
        await elementUpdated(list);
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        expect(seen).to.deep.equal([]);
        expect(current().unread_count).to.equal(4);
        stage.style.display = 'flex';
        await waitUntil(() => current().unread_count === 0);
        expect(seen).to.deep.equal([{channel_id: channelId, through_message_id: 'new-c'}]);
        expect(current().last_read_message_id).to.equal('new-c');
    });

    it('refreshes two visible channels independently and never duplicates a shared history', async () => {
        const {root} = await fixture.mount();
        const bus = getPlatformBus();
        await waitUntil(() => fixture.requests.includes('sync/channels/mark_read_requested'));
        fixture.confirm();
        const other = 'meeting';
        await seedHistory(other, {items: []});
        const visits: string[] = [];
        platformWs.request = async ({type, payload}) => {
            if (type === 'sync/channels/mark_read_requested') return {};
            if (type !== 'sync/messages/list_requested') throw new Error(type);
            const id = (payload as {channel_id: string}).channel_id;
            visits.push(id);
            if (id === other) throw new WsTransportError('room unavailable', 'unavailable');
            return {items: []};
        };
        const firstId = messages()[channelId]?.loadedId;
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'active', channel_id: other});
        bus.dispatch(CoreEvents.WS_CONNECTED, {});
        await waitUntil(() => messages()[channelId]?.loadedId !== firstId && !!messages()[other]?.error);
        expect(messages()[other]?.error).to.equal('room unavailable');
        expect(messages()[channelId]?.error).to.equal(null);
        expect(visits.sort()).to.deep.equal([other, channelId]);
        visits.length = 0;
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'another', channel_id: channelId});
        const secondId = messages()[channelId]?.loadedId;
        bus.dispatch(CoreEvents.WS_CONNECTED, {});
        await waitUntil(() => messages()[channelId]?.loadedId !== secondId);
        await elementUpdated(qs(root, 'sync-message-list'));
        expect(visits).to.deep.equal([channelId]);
    });
});
