/**
 * Бабл Sync: гость без сырого id, mic+From audio на одной линии, текст без воздуха шаблона.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated } from '../helpers/render.js';
import { resetPlatformState } from '../helpers/reset.js';
import { bootstrapPlatformBus, collectFactories, getPlatformBus, CoreEvents } from '@platform/lib/events/index.js';
import { registerFactory } from '@platform/lib/events/factory-registry.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { chatUiResource } from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import {
    messagesReactOp,
    messagesSendOp,
    messagesStoreSlice,
    messagesTranscribeAudioOp,
    messagesTranscribeCallOp,
    messagesTranscribeVideoOp,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import { callAcceptOp, callUiResource } from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import { seedSyncTranslations } from './fixtures.js';
import '../../../../apps/sync/ui/components/sync-message-bubble.js';
import { ensureTokensLoaded, q, qs, shadow, type TestEl } from '../helpers/dom.js';

const FACTORIES = [
    channelsResource,
    chatUiResource,
    messagesStoreSlice,
    messagesReactOp,
    messagesSendOp,
    messagesTranscribeAudioOp,
    messagesTranscribeVideoOp,
    messagesTranscribeCallOp,
    callAcceptOp,
    callUiResource,
];

function guestSpeechMessage() {
    return {
        message_id: 'm-guest-speech',
        channel_id: 'ch-meeting',
        sent_at: '2026-09-17T12:07:00Z',
        sender: {
            user_id: 'guest:8890baea:артем',
            display_name: 'guest:8890baea:артем',
            avatar_url: null,
        },
        contents: [
            {
                type: 'text/plain',
                data: { body: 'привееет!', origin: 'speech' },
            },
        ],
        reactions: [],
    };
}

function ownShortDmMessage() {
    return {
        message_id: 'm-own-short',
        channel_id: 'ch-dm',
        sent_at: '2026-09-17T12:08:00Z',
        sender: {
            user_id: 'user-me',
            display_name: 'Viktor',
            avatar_url: null,
        },
        contents: [
            {
                type: 'text/plain',
                data: { body: 'Хехе' },
            },
        ],
        reactions: [],
    };
}

describe('sync-message-bubble guest / speech / compact text', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        for (const factory of FACTORIES) registerFactory(factory);
        const collected = collectFactories(FACTORIES);
        bootstrapPlatformBus({
            baseUrl: '',
            routes: [],
            slices: collected.slices,
            effects: [],
        });
        seedSyncTranslations();
        await ensureTokensLoaded();
    });

    afterEach(() => fixtureCleanup());

    it('рендерит расшифровку по порядку, без потери одинаковых реплик и разбора HTML', async () => {
        const texts = ['Да', 'Да', '<img src=x onerror=alert(1)>'];
        const entries = texts.map((text, i) => ({text, display_name: i === 1 ? 'Анна' : 'артем'}));
        const message = {...guestSpeechMessage(), contents: [
            {type: 'call/transcript', order: 0, data: {call_id: 'call', entries, coverage_uncertain: true}},
        ]};
        const el = await fixture<TestEl>(html`
            <sync-message-bubble .message=${message} my-user-id="user-me"></sync-message-bubble>
        `);
        expect(qs(shadow(el), '[role="note"]').textContent).to.match(/микрофонов|microphone/);
        const list = qs(shadow(el), 'ol.transcript');
        expect([...list.querySelectorAll('bdi')].map(e => e.textContent)).to.deep.equal(['артем', 'Анна', 'артем']);
        expect([...list.querySelectorAll('span')].map(e => e.textContent)).to.deep.equal(texts);
        expect(list.querySelector('img')).to.equal(null);
        expect(list.textContent).not.to.contain('guest:');
    });

    it('помечает автора Flow в группе и не дублирует метку под шапкой личного чата', async () => {
        const sender = {user_id: 'u-agent', display_name: 'Lara', is_flow_employee: true};
        const message = {...ownShortDmMessage(), sender};
        const bubble = await fixture<TestEl>(html`
            <sync-message-bubble .message=${message} my-user-id="user-me"
                channel-type="group" data-position="single"></sync-message-bubble>`);
        const root = shadow(bubble);
        expect(root.querySelector('.avatar[data-employee] img')).not.to.equal(null);
        expect(qs(root, '.sender .employee-badge').textContent?.trim()).to.match(/AI|ИИ/);
        bubble.channelType = 'direct';
        await elementUpdated(bubble);
        expect(root.querySelector('.sender .employee-badge')).to.equal(null);
    });

    it('гость: иконка user + имя, сырой id не показывается', async () => {
        const el = await fixture<TestEl>(html`
            <sync-message-bubble
                .message=${guestSpeechMessage()}
                my-user-id="user-me"
                data-position="single"
            ></sync-message-bubble>
        `);
        await elementUpdated(el);
        const root = shadow(el);
        const sender = q(root!, '.sender');
        expect(sender).to.not.equal(null);
        expect(sender!.textContent).to.equal('артем');
        expect(sender!.textContent.includes('guest:')).to.equal(false);
        expect(sender!.classList.contains('guest')).to.equal(true);

        const avatar = q(root!, '.avatar.guest');
        expect(avatar).to.not.equal(null);
        const icon = q(avatar!, 'platform-icon');
        expect(icon).to.not.equal(null);
        expect(icon!.getAttribute('name')).to.equal('user');

        const events: any[] = [];
        getPlatformBus().subscribeAny((e: any) => events.push(e));
        (sender as TestEl).click();
        const modal = events.find((e) => e.type === CoreEvents.UI_MODAL_OPEN);
        expect(modal).to.equal(undefined);
    });

    it('From audio: mic и подпись на одной вертикали, без whitespace-flex', async () => {
        const el = await fixture<TestEl>(html`
            <sync-message-bubble
                .message=${guestSpeechMessage()}
                my-user-id="user-me"
                data-position="single"
            ></sync-message-bubble>
        `);
        await elementUpdated(el);
        const origin = qs(shadow(el), '.speech-origin');
        expect(origin).to.not.equal(null);
        const textNodes = [...origin!.childNodes].filter(
            (n) => n.nodeType === Node.TEXT_NODE && (n.textContent ?? '').trim() !== '',
        );
        expect(textNodes.length).to.equal(0);
        expect(origin!.children.length).to.equal(2);

        const icon = q(origin!, 'platform-icon');
        const label = q(origin!, 'span');
        expect(icon).to.not.equal(null);
        expect(label).to.not.equal(null);
        expect(label!.textContent).to.equal('From audio');

        const originStyle = getComputedStyle(origin)!;
        // Flex-item внутри .body--speech: computed display блочится в flex.
        expect(originStyle.display === 'flex' || originStyle.display === 'inline-flex').to.equal(true);
        expect(originStyle.alignItems).to.equal('center');
        expect(originStyle.whiteSpace).to.equal('nowrap');

        const iconBox = icon!.getBoundingClientRect();
        const labelBox = label!.getBoundingClientRect();
        const iconMid = (iconBox.top + iconBox.bottom) / 2;
        const labelMid = (labelBox.top + labelBox.bottom) / 2;
        expect(Math.abs(iconMid - labelMid)).to.be.lessThan(2);
    });

    it('короткий свой текст: pre-wrap только на body-text, пузырь без индента шаблона', async () => {
        const el = await fixture<TestEl>(html`
            <div style="width: 420px;">
                <sync-message-bubble
                    .message=${ownShortDmMessage()}
                    my-user-id="user-me"
                    data-position="single"
                ></sync-message-bubble>
            </div>
        `);
        const bubbleEl = qs(el!, 'sync-message-bubble');
        await elementUpdated(bubbleEl);
        const root = shadow(bubbleEl);
        const body = qs(root!, '.body');
        const bodyText = qs(root!, '.body-text');
        const bubble = q(root!, '.bubble');
        expect(body).to.not.equal(null);
        expect(bodyText).to.not.equal(null);
        expect(bubble).to.not.equal(null);

        expect(getComputedStyle(body).whiteSpace).to.equal('normal')!;
        expect(getComputedStyle(bodyText).whiteSpace).to.equal('pre-wrap')!;
        expect(bodyText!.textContent).to.equal('Хехе');

        const bubbleBox = bubble!.getBoundingClientRect();
        const textBox = bodyText!.getBoundingClientRect();
        expect(bubbleBox.height).to.be.lessThan(textBox.height + 48);
        expect(bubbleBox.width).to.be.lessThan(220);
    });
});
