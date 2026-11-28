/**
 * Дозагрузка истории Sync: отказ снимает спиннер и пишет причину над лентой.
 * Сообщения, которые уже на экране, остаются.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { chatUiResource } from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import { callAcceptOp } from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import {
    messagesLoadNewerOp,
    messagesLoadOlderOp,
    messagesReactOp,
    messagesStoreSlice,
    messagesTranscribeAudioOp,
    messagesTranscribeCallOp,
    messagesTranscribeVideoOp,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import '../../../../apps/sync/ui/components/sync-message-list.js';
import { q, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_LOADING = '/tmp/sync-older-loading.png';
const SHOT_FAILED = '/tmp/sync-older-failed.png';
const CHANNEL_ID = 'ch-older';
const FAILURE = 'history unavailable';

const FACTORIES = [
    channelsResource,
    chatUiResource,
    companyMembersResource,
    messagesStoreSlice,
    messagesLoadOlderOp,
    messagesLoadNewerOp,
    messagesReactOp,
    messagesTranscribeAudioOp,
    messagesTranscribeVideoOp,
    messagesTranscribeCallOp,
    callAcceptOp,
];

const realRequest = platformWs.request;

function loadTokens() {
    return new Promise<void>((resolve, reject) => {
        const existing = document.querySelector(`link[rel="stylesheet"][href="${TOKENS_HREF}"]`);
        if (existing) {
            resolve();
            return;
        }
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = TOKENS_HREF;
        link.onload = () => resolve();
        link.onerror = () => reject(new Error(`tokens.css: ${TOKENS_HREF}`));
        document.head.appendChild(link);
    });
}

function seedSyncTranslations() {
    const bus = getPlatformBus();
    const previous = bus.getState().i18n.translations.en;
    bus.dispatch(
        CoreEvents.I18N_LOCALE_LOADED,
        { locale: 'en', bundle: { ...previous, sync: syncEn } },
        { source: 'system' },
    );
    bus.dispatch(
        CoreEvents.I18N_LOCALE_CHANGED,
        { locale: 'en', default_namespace: 'sync' },
        { source: 'system' },
    );
}

describe('sync older history failure', () => {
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
        getPlatformBus().dispatch('sync/messages_store/history_older_loaded', {
            channelId: CHANNEL_ID,
            items: [{
                message_id: 'm-visible',
                channel_id: CHANNEL_ID,
                contents: [{ type: 'text/plain', data: { body: 'Уже в ленте' }, order: 0 }],
                sender: { user_id: 'user-me', display_name: 'Me' },
                sent_at: '2026-11-28T12:00:00Z',
                status: 'delivered',
            }],
            hasOlder: true,
            oldestCursor: 'cursor-1',
        });
        seedSyncTranslations();
        await loadTokens();
        await setViewport({ width: 480, height: 420 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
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
        const loadingBox = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_LOADING,
            x: loadingBox.x,
            y: loadingBox.y,
            width: loadingBox.width,
            height: loadingBox.height,
        });
        await waitUntil(() => {
            const alert = q(root, '[role="alert"]');
            return alert !== null && (alert.textContent ?? '').includes('Could not load older messages: history unavailable');
        });
        const visible = q(root, 'sync-message-bubble');
        if (visible === null) throw new Error('visible message required');
        expect(shadow(visible).textContent).to.include('Уже в ленте');
        expect(q(root, '[role="status"]')).to.equal(null);
        const failedBox = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_FAILED,
            x: failedBox.x,
            y: failedBox.y,
            width: failedBox.width,
            height: failedBox.height,
        });
    });
});
