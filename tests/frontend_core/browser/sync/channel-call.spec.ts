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
