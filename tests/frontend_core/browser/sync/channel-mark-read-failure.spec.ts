/**
 * Открытие канала: отказ отметить прочитанным виден полосой под шапкой.
 * Сообщение в ленте остаётся.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { channelMarkReadOp, channelTypingOp, channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { chatUiResource } from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import { callAcceptOp, callHangupOp, callInviteOp, callUiResource } from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import { threadsResource } from '../../../../apps/sync/ui/events/resources/threads.resource.js';
import {
    messagesEditOp,
    messagesDeleteOp,
    messagesLoadNewerOp,
    messagesLoadOlderOp,
    messagesPinOp,
    messagesReactOp,
    messagesResource,
    messagesSendOp,
    messagesStoreSlice,
    messagesTranscribeAudioOp,
    messagesTranscribeCallOp,
    messagesTranscribeVideoOp,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import '../../../../apps/sync/ui/pages/sync-channel-page.js';
import { q, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_PENDING = '/tmp/sync-mark-read-pending.png';
const SHOT_FAILED = '/tmp/sync-mark-read-failed.png';
const CHANNEL_ID = 'ch-read';
const FAILURE = 'read cursor rejected';

const CHANNEL = {
    channel_id: CHANNEL_ID,
    name: 'Команда',
    type: 'group',
    namespace: 'default',
    is_private: false,
    created_at: '2026-11-28T10:00:00Z',
    created_by_user_id: 'user-me',
    unread_count: 2,
};

const MESSAGE = {
    message_id: 'm-read',
    channel_id: CHANNEL_ID,
    contents: [{ type: 'text/plain', data: { body: 'Нужно посмотреть' }, order: 0 }],
    sender: { user_id: 'user-other', display_name: 'Аня' },
    sent_at: '2026-11-28T12:00:00Z',
    status: 'delivered',
};

const FACTORIES = [
    channelsResource,
    channelMarkReadOp,
    channelTypingOp,
    chatUiResource,
    companyMembersResource,
    callUiResource,
    callInviteOp,
    callHangupOp,
    callAcceptOp,
    threadsResource,
    messagesResource,
    messagesStoreSlice,
    messagesSendOp,
    messagesEditOp,
    messagesDeleteOp,
    messagesPinOp,
    messagesReactOp,
    messagesLoadOlderOp,
    messagesLoadNewerOp,
    messagesTranscribeAudioOp,
    messagesTranscribeVideoOp,
    messagesTranscribeCallOp,
    platformFileCreateOp,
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

describe('sync channel mark read failure', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        platformWs.request = (opts) => {
            if (opts.type === 'sync/channels/mark_read_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'unavailable')), 400);
                });
            }
            if (opts.type === 'sync/messages/list_requested') {
                return Promise.resolve({ items: [MESSAGE], has_older: false, has_newer: false });
            }
            if (opts.type === 'sync/channels/list_requested') {
                return Promise.resolve({ items: [CHANNEL], total: 1, limit: 200, offset: 0 });
            }
            if (opts.type === 'sync/company_members/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'ws_stub'));
        };
        bootstrapTestBus({ factories: FACTORIES });
        seedSyncTranslations();
        await loadTokens();
        await setViewport({ width: 520, height: 640 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('отказ виден под шапкой, сообщение остаётся в ленте', async () => {
        const stage = await fixture<TestEl>(html`
            <div id="read-stage" style="box-sizing:border-box;width:480px;height:560px;display:flex;flex-direction:column;background:var(--bg-primary);">
                <sync-channel-page .channelId=${CHANNEL_ID} style="flex:1;min-height:0;"></sync-channel-page>
            </div>
        `);
        await elementUpdated(stage);
        const page = stage.querySelector('sync-channel-page');
        if (page === null) throw new Error('channel page required');
        const root = shadow(page);
        seedSyncTranslations();
        await waitUntil(() => {
            const status = q(root, '[role="status"]');
            return status !== null && (status.textContent ?? '').includes('Marking as read…');
        });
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
            return alert !== null && (alert.textContent ?? '').includes('Could not mark as read: read cursor rejected');
        });
        const list = q(root, 'sync-message-list');
        if (list === null) throw new Error('message list required');
        const bubble = q(shadow(list), 'sync-message-bubble');
        if (bubble === null) throw new Error('message required');
        expect(shadow(bubble).textContent).to.include('Нужно посмотреть');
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
