/**
 * Правка сообщения Sync: отказ транспорта не закрывает режим редактирования
 * и не стирает текст. Причина видна под полем.
 */

import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { channelTypingOp, channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import {
    messagesEditOp,
    messagesSendOp,
    messagesStoreSlice,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import syncEn from '../../../../core/i18n/translations/en/sync.json' with { type: 'json' };
import '../../../../apps/sync/ui/components/sync-message-composer.js';
import { q, shadow, type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT_SAVING = '/tmp/sync-message-edit-saving.png';
const SHOT_FAILED = '/tmp/sync-message-edit-failed.png';
const CHANNEL_ID = 'ch-edit';
const MESSAGE_ID = 'm-edit';
const DRAFT = 'Старый текст';
const FAILURE = 'edit rejected';

const FACTORIES = [
    channelsResource,
    channelTypingOp,
    companyMembersResource,
    messagesStoreSlice,
    messagesSendOp,
    messagesEditOp,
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

describe('sync message edit failure', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        platformWs.request = (opts) => {
            if (opts.type === 'sync/messages/edit_requested') {
                return new Promise((_resolve, reject) => {
                    setTimeout(() => reject(new WsTransportError(FAILURE, 'invalid')), 350);
                });
            }
            if (opts.type === 'sync/company_members/list_requested') {
                return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
            }
            return Promise.reject(new WsTransportError(`unexpected command ${opts.type}`, 'ws_stub'));
        };
        bootstrapTestBus({ factories: FACTORIES });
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

    it('отказ оставляет текст в режиме редактирования и показывает причину', async () => {
        const bus = getPlatformBus();
        bus.dispatch('sync/messages_store/history_older_loaded', {
            channelId: CHANNEL_ID,
            items: [{
                message_id: MESSAGE_ID,
                channel_id: CHANNEL_ID,
                contents: [{ type: 'text/plain', data: { body: DRAFT }, order: 0 }],
                sender: { user_id: 'user-me', display_name: 'Me' },
                sent_at: '2026-11-28T12:00:00Z',
            }],
            hasOlder: false,
        });
        const stage = await fixture<TestEl>(html`
            <div id="edit-stage" style="box-sizing:border-box;width:440px;padding:24px;background:var(--bg-primary);">
                <sync-message-composer .channelId=${CHANNEL_ID}></sync-message-composer>
            </div>
        `);
        await elementUpdated(stage);
        bus.dispatch('sync/messages_store/edit_mode_set', { messageId: MESSAGE_ID });
        const composer = stage.querySelector('sync-message-composer');
        if (composer === null) throw new Error('composer required');
        const root = shadow(composer);
        await waitUntil(() => {
            const field = q(root, 'textarea');
            return field instanceof HTMLTextAreaElement && field.value === DRAFT;
        });
        seedSyncTranslations();
        const send = q(root, 'button.send');
        if (send === null) throw new Error('send button required');
        send.click();
        await waitUntil(() => {
            const mode = q(root, '.mode-bar');
            return mode !== null && (mode.textContent ?? '').includes('Saving…');
        });
        const savingBox = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_SAVING,
            x: savingBox.x,
            y: savingBox.y,
            width: savingBox.width,
            height: savingBox.height,
        });
        await waitUntil(() => {
            const alert = q(root, '[role="alert"]');
            return alert !== null && (alert.textContent ?? '').includes('Could not save: edit rejected');
        });
        const field = q(root, 'textarea');
        if (!(field instanceof HTMLTextAreaElement)) throw new Error('textarea required');
        expect(field.value).to.equal(DRAFT);
        const mode = q(root, '.mode-bar');
        if (mode === null) throw new Error('edit mode bar required');
        expect(mode.textContent).to.include('Editing');

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_FAILED,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
