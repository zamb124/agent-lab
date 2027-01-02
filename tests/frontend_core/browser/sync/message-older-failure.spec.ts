/**
 * Дозагрузка истории Sync: отказ снимает спиннер и пишет причину над лентой.
 * Сообщения, которые уже на экране, остаются.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { setViewport } from '@web/test-runner-commands';
import { channelMarkReadOp, channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { chatUiResource } from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import { callAcceptOp, callUiResource } from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import {
    messagesResource,
    messagesReactOp,
    messagesSendOp,
    messagesStoreSlice,
    messagesTranscribeAudioOp,
    messagesTranscribeCallOp,
    messagesTranscribeVideoOp,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import { shot } from '../helpers/screenshot.js';
import { seedHistory, seedSyncTranslations } from './fixtures.js';
import '../../../../apps/sync/ui/components/sync-message-list.js';
import { ensureTokensLoaded, q, shadow, type TestEl } from '../helpers/dom.js';

const SHOT_LOADING = '/tmp/sync-older-loading.png';
const SHOT_FAILED = '/tmp/sync-older-failed.png';
const CHANNEL_ID = 'ch-older';
const FAILURE = 'history unavailable';

const FACTORIES = [
    channelMarkReadOp, channelsResource,
    chatUiResource,
    companyMembersResource,
    messagesStoreSlice,
    messagesResource,
    messagesReactOp,
    messagesSendOp,
    messagesTranscribeAudioOp,
    messagesTranscribeVideoOp,
    messagesTranscribeCallOp,
    callAcceptOp,
    callUiResource,
];

const realRequest = platformWs.request;

describe('Sync message history', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        platformWs.request = (opts) => {
            if (opts.type === 'sync/messages/list_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 350);
                });
            }
            if (opts.type === 'sync/company_members/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'ws_stub'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        await seedHistory(CHANNEL_ID, {
            items: [{
                message_id: 'm-visible',
                channel_id: CHANNEL_ID,
                contents: [{ type: 'text/plain', data: { body: 'Уже в ленте' }, order: 0 }],
                sender: { user_id: 'user-me', display_name: 'Me' },
                sent_at: '2026-11-28T12:00:00Z',
                status: 'delivered',
            }],
            next_cursor: 'cursor-1',
        });
        seedSyncTranslations();
        await ensureTokensLoaded();
        await setViewport({ width: 480, height: 420 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('keeps new arrivals below the reading position and leaves the timeline unobstructed', async () => {
        await setViewport({width: 320, height: 480});
        const entry = (index: number) => ({
            message_id: 'incoming-' + index,
            channel_id: CHANNEL_ID,
            contents: [{type: 'text/plain', data: {body: 'Message ' + index}, order: 0}],
            sender: {user_id: 'peer', display_name: 'Peer'},
            sent_at: new Date(Date.UTC(2026, 11, 1, 10, index)).toISOString(),
        });
        await seedHistory(CHANNEL_ID, {items: Array.from({length: 24}, (_, index) => entry(index))});
        const view = await fixture<TestEl>(html`
            <sync-message-list .channelId=${CHANNEL_ID} my-user-id="user-me" channel-type="channel"
                style="height:360px; width:320px"></sync-message-list>
        `);
        const root = shadow(view);
        const scroll = root.querySelector<HTMLElement>('.scroll');
        if (!scroll) throw new Error('Missing timeline');
        const atEnd = () => scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop <= 1;
        await waitUntil(() => scroll.scrollTop > 200 && atEnd());
        scroll.scrollTop = 120;
        await waitUntil(() => !!root.querySelector('.unread-jump'));
        for (const id of [24, 24, 25]) getPlatformBus().dispatch('sync/message/created', entry(id));
        await waitUntil(() => root.querySelector('.unread-jump span')?.textContent === '2');
        const bubbles = Array.from(root.querySelectorAll('sync-message-bubble'));
        expect(bubbles.filter(row => row.shadowRoot?.querySelector('.bubble-stack[data-remote-change]'))
            .map(row => row.getAttribute('data-id'))).to.deep.equal(['incoming-24', 'incoming-25']);
        const button = root.querySelector<HTMLButtonElement>('.unread-jump');
        if (!button) throw new Error('Missing jump action');
        expect(scroll.scrollTop).to.equal(120);
        expect(button.getBoundingClientRect().top).to.be.at.least(scroll.getBoundingClientRect().bottom);
        expect(button.getBoundingClientRect().bottom).to.be.at.most(view.getBoundingClientRect().bottom);
        expect(view.scrollWidth).to.equal(view.clientWidth);
        button.click();
        await waitUntil(() => atEnd() && !root.querySelector('.unread-jump'), undefined, {timeout: 2000});
    });

    it('отказ оставляет видимые сообщения и пишет причину', async () => {
        const stage = await fixture<TestEl>(html`
            <div id="older-stage" style="box-sizing:border-box;width:440px;height:360px;display:flex;flex-direction:column;background:var(--bg-primary);">
                <sync-message-list
                    .channelId=${CHANNEL_ID}
                    my-user-id="user-me"
                    channel-type="channel"
                    style="flex:1;min-height:0;"
                ></sync-message-list>
            </div>
        `);
        await elementUpdated(stage);
        const list = stage.querySelector('sync-message-list');
        if (list === null) throw new Error('message list required');
        const root = shadow(list);
        seedSyncTranslations();
        const scroller = q(root, '.scroll');
        if (!(scroller instanceof HTMLElement)) throw new Error('scroll container required');
        scroller.scrollTop = 0;
        scroller.dispatchEvent(new Event('scroll'));
        await waitUntil(() => {
            const status = q(root, '[role="status"]');
            return status !== null && (status.textContent ?? '').includes('Loading older messages…');
        });
        const bubble = q(root, 'sync-message-bubble');
        if (bubble === null) throw new Error('visible message required');
        expect(shadow(bubble).textContent).to.include('Уже в ленте');
        await shot(stage, SHOT_LOADING);
        await waitUntil(() => {
            const alert = q(root, '[role="alert"]');
            return alert !== null && (alert.textContent ?? '').includes('Could not load older messages: history unavailable');
        });
        const visible = q(root, 'sync-message-bubble');
        if (visible === null) throw new Error('visible message required');
        expect(shadow(visible).textContent).to.include('Уже в ленте');
        expect(q(root, '[role="status"]')).to.equal(null);
        await shot(stage, SHOT_FAILED);
    });
});
