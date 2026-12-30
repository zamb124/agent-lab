/**
 * Первая загрузка ленты: отказ не выглядит как пустой чат.
 * Пока запрос идёт, виден каркас и подпись. После отказа — причина.
 */

import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs } from '@platform/lib/events/effects/ws.effect.js';
import { useChannel } from './channel-fixture.js';
import { shot } from '../helpers/screenshot.js';
import { fixture, html, expect, waitUntil } from '../helpers/render.js';
import { q, shadow, type TestEl } from '../helpers/dom.js';

const SHOT_LOADING = '/tmp/sync-initial-loading.png';
const SHOT_FAILED = '/tmp/sync-initial-failed.png';
const CHANNEL_ID = 'ch-load';
const FAILURE = 'feed unavailable';

describe('sync initial message load failure', () => {
    const channel = useChannel({ channelId: CHANNEL_ID, failure: FAILURE, pending: 'load', unread: 0 });
    const { requests } = channel;

    it('обновляет открытый чат после переподключения и помечает прочитанной только полученную историю', async () => {
        const {list} = await channel.mount();
        const root = shadow(list);
        await channel.reject();
        await waitUntil(() => !!root.querySelector('button.retry-history'));
        let text = 'До обрыва';
        const seen: unknown[] = [];
        let id = 'row';
        platformWs.request = async ({type, payload}) => {
            requests.push(type);
            if (type === 'sync/channels/mark_read_requested') {
                seen.push(payload);
                return {};
            }
            if (type !== 'sync/messages/list_requested') throw new Error(type);
            return {items: [{
                channel_id: CHANNEL_ID, message_id: id, sent_at: '2026-11-28T12:00:00Z',
                sender: {user_id: 'peer', display_name: 'Наташа'},
                contents: [{type: 'text/plain', data: {body: text}}],
            }]};
        };
        root.querySelector<HTMLButtonElement>('button.retry-history')?.click();
        await waitUntil(() => !!root.querySelector('sync-message-bubble'));
        const body = () => shadow(root.querySelector('sync-message-bubble')!).textContent;
        expect(body()).to.include(text);
        await waitUntil(() => seen.length === 1);
        id = 'later';
        text = 'После обрыва';
        getPlatformBus().dispatch(CoreEvents.WS_CONNECTED, {});
        await waitUntil(() => !!body()?.includes(text));
        await waitUntil(() => seen.length === 2);
        expect(seen).to.deep.equal([
            {channel_id: CHANNEL_ID, through_message_id: 'row'},
            {channel_id: CHANNEL_ID, through_message_id: 'later'},
        ]);
        expect(requests.filter(type => type === 'sync/channels/mark_read_requested')).to.have.length(2);
        expect(requests.filter(type => type === 'sync/messages/list_requested')).to.have.length(3);
        expect(root.querySelector('[role=alert]')).to.equal(null);
    });

    it('у недоступного канала остаётся выход из чата без вечной загрузки и повторного предупреждения', async () => {
        const page = await fixture<TestEl>(html`<sync-channel-page .channelId=${'missing'}></sync-channel-page>`);
        const root = shadow(page);
        const header = shadow(root.querySelector('sync-chat-header')!);
        const list = shadow(root.querySelector('sync-message-list')!);
        await channel.reject();
        await waitUntil(() => !!list.querySelector('[role="alert"]'));
        expect(header.querySelector('.back-btn')?.getBoundingClientRect().width).to.be.greaterThan(0);
        expect(header.querySelector('.title')?.textContent).to.equal('Channel');
        expect(header.querySelector('.motion-skeleton')).to.equal(null);
        expect(root.querySelector('.read-error')).to.equal(null);
        expect(root.querySelector('sync-message-composer')).to.equal(null);
        expect(requests.filter(type => type === 'sync/channels/list_requested')).to.have.length(1);
        expect(requests.filter(type => type === 'sync/company_members/list_requested')).to.have.length(1);
        expect(requests).not.to.include('sync/channels/mark_read_requested');
    });

    it('leaves a revoked conversation even while its first history request is pending', async () => {
        const {page} = await channel.mount();
        const exits: unknown[][] = [];
        const bus = getPlatformBus();
        Object.assign(page, {navigate: (...args:unknown[]) => exits.push(args)});
        bus.dispatch('sync/context/channel_revoked', {channel_id:'other', active:false});
        expect(exits).to.have.length(0);
        bus.dispatch('sync/context/channel_revoked', {channel_id:CHANNEL_ID, active:true});
        await waitUntil(() => exits.length === 1);
        expect(exits).to.deep.equal([['shell', {}, {replace:true, search:''}]]);
        await channel.reject();
        expect(shadow(page).querySelector('sync-message-composer')).to.equal(null);
    });

    it('отказ не выглядит пустым чатом и показывает причину', async () => {
        const { stage, list } = await channel.mount();
        const listRoot = shadow(list);
        await waitUntil(() => (listRoot.textContent ?? '').includes('Loading messages…'));
        await shot(stage, SHOT_LOADING);
        await channel.reject();
        await waitUntil(() => {
            const alert = q(listRoot, '[role="alert"]');
            return alert !== null && (alert.textContent ?? '').includes('Could not load messages: feed unavailable');
        });
        expect(q(listRoot, 'sync-message-bubble')).to.equal(null);
        await shot(stage, SHOT_FAILED);
    });
});
