/**
 * Удаление сообщения Sync: пузырь остаётся видимым, пока сервер не подтвердил.
 * Отказ возвращает обычный вид и пишет причину под сообщением.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { chatUiResource } from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import { callAcceptOp } from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import {
    messagesDeleteOp,
    messagesReactOp,
    messagesStoreSlice,
    messagesTranscribeAudioOp,
    messagesTranscribeCallOp,
    messagesTranscribeVideoOp,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import '../../../../apps/sync/ui/components/sync-message-bubble.js';
import '../../../../apps/sync/ui/components/sync-selection-bar.js';
import { q, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_DELETING = '/tmp/sync-message-deleting.png';
const SHOT_FAILED = '/tmp/sync-message-delete-failed.png';
const CHANNEL_ID = 'ch-del';
const MESSAGE_ID = 'm-del';
const BODY = 'Уберём это';
const FAILURE = 'delete rejected';

const FACTORIES = [
    channelsResource,
    chatUiResource,
    messagesStoreSlice,
    messagesDeleteOp,
    messagesReactOp,
    messagesTranscribeAudioOp,
    messagesTranscribeVideoOp,
    messagesTranscribeCallOp,
    callAcceptOp,
];

const MESSAGE = {
    message_id: MESSAGE_ID,
    channel_id: CHANNEL_ID,
    contents: [{ type: 'text/plain', data: { body: BODY }, order: 0 }],
    sender: { user_id: 'user-me', display_name: 'Me' },
    sent_at: '2026-11-28T12:00:00Z',
    status: 'delivered',
};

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

function shot(stage: Element, path: string) {
    const box = stage.getBoundingClientRect();
    return executeServerCommand('review-screenshot', {
        path,
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
    });
}

describe('sync message delete failure', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        platformWs.request = (opts) => {
            if (opts.type === 'sync/messages/delete_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'invalid')), 350);
                });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'ws_stub'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        const bus = getPlatformBus();
        bus.dispatch('sync/chat_ui/selection_toggled', null);
        bus.dispatch('sync/chat_ui/message_selection_toggled', { messageId: MESSAGE_ID });
        seedSyncTranslations();
        await loadTokens();
        await setViewport({ width: 480, height: 360 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('отказ оставляет текст сообщения и показывает причину', async () => {
        const stage = await fixture<TestEl>(html`
            <div id="delete-stage" style="box-sizing:border-box;width:440px;padding:24px;background:var(--bg-primary);display:flex;flex-direction:column;gap:12px;">
                <sync-selection-bar .channelId=${CHANNEL_ID}></sync-selection-bar>
                <sync-message-bubble
                    .message=${MESSAGE}
                    my-user-id="user-me"
                    data-position="single"
                ></sync-message-bubble>
            </div>
        `);
        await elementUpdated(stage);
        const bar = stage.querySelector('sync-selection-bar');
        const bubble = stage.querySelector('sync-message-bubble');
        if (bar === null || bubble === null) throw new Error('delete stage required');
        seedSyncTranslations();
        const action = q(shadow(bar), 'platform-button[variant="ghost-danger"]');
        if (action === null) throw new Error('delete action required');
        const remove = q(shadow(action), 'button');
        if (remove === null) throw new Error('delete button required');
        remove.click();
        const bubbleRoot = shadow(bubble);
        await waitUntil(() => {
            const status = q(bubbleRoot, '[role="status"]');
            return status !== null && (status.textContent ?? '').includes('Deleting…');
        });
        expect(bubbleRoot.textContent).to.include(BODY);
        await shot(stage, SHOT_DELETING);
        await waitUntil(() => {
            const alert = q(bubbleRoot, '[role="alert"]');
            return alert !== null && (alert.textContent ?? '').includes('Could not delete: delete rejected');
        });
        expect(bubbleRoot.textContent).to.include(BODY);
        expect(q(bubbleRoot, '[role="status"]')).to.equal(null);
        await shot(stage, SHOT_FAILED);
    });
});
