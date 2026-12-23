/**
 * Первая загрузка ленты: отказ не выглядит как пустой чат.
 * Пока запрос идёт, виден каркас и подпись. После отказа — причина.
 */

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
