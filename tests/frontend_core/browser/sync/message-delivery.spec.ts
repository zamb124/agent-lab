/**
 * Отправка Sync: отказ транспорта остаётся на пузыре текстом и кнопкой повтора.
 * `run()` резолвится и при ошибке, поэтому отказ пишет `messagesSendOp.onFailure`.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents } from '@platform/lib/events/index.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { isPlainRecord } from '@platform/lib/events/payload.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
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
import { callAcceptOp } from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import '../../../../apps/sync/ui/components/sync-message-bubble.js';
import { q, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/sync-message-delivery.png';
const CHANNEL_ID = 'ch-delivery';
const FAILED_LOCAL_ID = 'local-failed';
const FAILURE = 'channel unavailable';

const FACTORIES = [
    channelsResource,
    chatUiResource,
    messagesStoreSlice,
    messagesSendOp,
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

function ownMessage(localId: string, body: string, delivery: { pending: boolean } | { error: string }) {
    return {
        local_id: localId,
        message_id: localId,
        channel_id: CHANNEL_ID,
        contents: [{ type: 'text/plain', data: { body }, order: 0 }],
        sender: { user_id: 'user-me', display_name: 'Me' },
        sent_at: '2026-11-28T12:00:00Z',
        status: 'sending',
        _pending: 'pending' in delivery ? delivery.pending : false,
        _error: 'error' in delivery ? delivery.error : null,
    };
}

function deliveryError(localId: string): string | null {
    const state = getPlatformBus().getState();
    const store = state.syncMessagesStore;
    if (!isPlainRecord(store) || !isPlainRecord(store.byChannelId)) {
        throw new Error('messages store required');
    }
    const channel = store.byChannelId[CHANNEL_ID];
    if (!isPlainRecord(channel) || !isPlainRecord(channel.pendingByLocalId)) return null;
    const pending = channel.pendingByLocalId[localId];
    if (!isPlainRecord(pending) || typeof pending._error !== 'string') return null;
    return pending._error;
}

describe('sync message delivery', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        platformWs.request = (opts) => {
            if (opts.type === 'sync/messages/send_requested') {
                return Promise.reject(new WsTransportError(FAILURE, 'unavailable'));
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'ws_stub'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedSyncTranslations();
        await loadTokens();
        await setViewport({ width: 480, height: 520 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('отказ транспорта виден на пузыре, отправка ещё идёт — часы и подпись', async () => {
        const bus = getPlatformBus();
        bus.dispatch('sync/messages_store/optimistic_added', {
            channelId: CHANNEL_ID,
            item: ownMessage(FAILED_LOCAL_ID, 'Не дошло', { pending: true }),
        });
        bus.dispatch(messagesSendOp.events.REQUESTED, {
            channel_id: CHANNEL_ID,
            body: {
                local_id: FAILED_LOCAL_ID,
                contents: [{ type: 'text/plain', data: { body: 'Не дошло' }, order: 0 }],
            },
        });
        await waitUntil(() => deliveryError(FAILED_LOCAL_ID) === FAILURE);
        seedSyncTranslations();

        const stage = await fixture<TestEl>(html`
            <div id="delivery-stage" style="box-sizing:border-box;width:420px;padding:28px 24px;background:var(--bg-primary);display:flex;flex-direction:column;gap:18px;">
                <sync-message-bubble
                    .message=${ownMessage('local-sending', 'Уходит в канал', { pending: true })}
                    my-user-id="user-me"
                    data-position="single"
                ></sync-message-bubble>
                <sync-message-bubble
                    .message=${ownMessage(FAILED_LOCAL_ID, 'Не дошло', { error: FAILURE })}
                    my-user-id="user-me"
                    data-position="single"
                ></sync-message-bubble>
            </div>
        `);
        await elementUpdated(stage);
        const bubbles = stage.querySelectorAll('sync-message-bubble');
        expect(bubbles.length).to.equal(2);
        const sendingEl = bubbles.item(0);
        const failedEl = bubbles.item(1);
        if (sendingEl === null || failedEl === null) {
            throw new Error('delivery stage: two bubbles required');
        }
        const sending = shadow(sendingEl);
        const failed = shadow(failedEl);
        const sendingStatus = q(sending, '[role="status"]');
        expect(sendingStatus).to.not.equal(null);
        expect(sendingStatus!.textContent).to.include('Sending…');
        const alert = q(failed, '[role="alert"]');
        expect(alert).to.not.equal(null);
        expect(alert!.textContent).to.include('Not delivered: channel unavailable');
        expect(alert!.textContent).to.include('Retry send');

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
