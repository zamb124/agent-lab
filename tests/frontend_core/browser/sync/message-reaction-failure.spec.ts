/**
 * Реакция Sync: подтверждённый счётчик не меняется до ответа сервера.
 * Пока запрос идёт, под пузырём пунктирная реакция; отказ пишет причину.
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
    messagesReactOp,
    messagesStoreSlice,
    messagesTranscribeAudioOp,
    messagesTranscribeCallOp,
    messagesTranscribeVideoOp,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import '../../../../apps/sync/ui/components/sync-message-bubble.js';
import { q, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/sync-message-reaction-pending.png';
const SHOT_FAILED = '/tmp/sync-message-reaction-failed.png';
const FAILURE = 'reaction rejected';

const FACTORIES = [
    channelsResource,
    chatUiResource,
    messagesStoreSlice,
    messagesReactOp,
    messagesTranscribeAudioOp,
    messagesTranscribeVideoOp,
    messagesTranscribeCallOp,
    callAcceptOp,
];

const MESSAGE = {
    message_id: 'm-react',
    channel_id: 'ch-react',
    contents: [{ type: 'text/plain', data: { body: 'Хорошая мысль' }, order: 0 }],
    sender: { user_id: 'user-me', display_name: 'Me' },
    sent_at: '2026-11-28T12:00:00Z',
    status: 'delivered',
    reactions: [{ emoji: '👍', user_id: 'user-other', created_at: '2026-11-28T12:01:00Z' }],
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

describe('sync message reaction failure', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        platformWs.request = (opts) => {
            if (opts.type === 'sync/messages/react_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'invalid')), 350);
                });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'ws_stub'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedSyncTranslations();
        await loadTokens();
        await setViewport({ width: 480, height: 320 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('отказ не меняет счётчик и показывает причину', async () => {
        const stage = await fixture<TestEl>(html`
            <div id="reaction-stage" style="box-sizing:border-box;width:440px;padding:24px;background:var(--bg-primary);">
                <sync-message-bubble
                    .message=${MESSAGE}
                    my-user-id="user-me"
                    data-position="single"
                ></sync-message-bubble>
            </div>
        `);
        await elementUpdated(stage);
        const bubble = stage.querySelector('sync-message-bubble');
        if (bubble === null) throw new Error('bubble required');
        const root = shadow(bubble);
        seedSyncTranslations();
        const chip = q(root, '.reactions .reaction');
        if (chip === null) throw new Error('reaction chip required');
        expect(chip.textContent).to.include('1');
        chip.click();
        await waitUntil(() => {
            const status = q(root, '[role="status"]');
            return status !== null && (status.textContent ?? '').includes('Saving reaction…');
        });
        expect(chip.textContent).to.include('1');
        const pendingBox = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_PENDING,
            x: pendingBox.x,
            y: pendingBox.y,
            width: pendingBox.width,
            height: pendingBox.height,
        });
        await waitUntil(() => {
            const alert = q(root, '[role="alert"]');
            return alert !== null && (alert.textContent ?? '').includes('Could not save reaction: reaction rejected');
        });
        expect(chip.textContent).to.include('1');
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
