/**
 * Первая загрузка ленты: отказ не выглядит как пустой чат.
 * Пока запрос идёт, виден каркас и подпись. После отказа — причина.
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
import { ensureTokensLoaded, q, shadow, type TestEl } from '../helpers/dom.js';

const SHOT_LOADING = '/tmp/sync-initial-loading.png';
const SHOT_FAILED = '/tmp/sync-initial-failed.png';
const CHANNEL_ID = 'ch-load';
const FAILURE = 'feed unavailable';

const CHANNEL = {
    channel_id: CHANNEL_ID,
    name: 'Команда',
    type: 'group',
    namespace: 'default',
    is_private: false,
    created_at: '2026-11-28T10:00:00Z',
    created_by_user_id: 'user-me',
    unread_count: 0,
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

describe('sync initial message load failure', () => {
    let requests: string[];
    let rejectLoad: (() => void) | undefined;
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        requests = [];
        rejectLoad = undefined;
        platformWs.request = (opts) => {
            requests.push(opts.type);
            if (opts.type === 'sync/messages/list_requested') {
                return new Promise((_resolve, reject) => {
                    rejectLoad = () => reject(new WsTransportError(FAILURE, 'unavailable'));
                });
            }
            if (opts.type === 'sync/channels/mark_read_requested') {
                return Promise.resolve({});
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
        await ensureTokensLoaded();
        await setViewport({ width: 520, height: 640 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    async function failLoading() {
        await waitUntil(() => rejectLoad !== undefined);
        if (!rejectLoad) throw new Error('messages request required');
        rejectLoad();
    }

    afterEach(() => {
        platformWs.request = realRequest;
        fixtureCleanup();
    });

    it('у недоступного канала остаётся выход из чата без вечной загрузки и повторного предупреждения', async () => {
        const page = await fixture<TestEl>(html`<sync-channel-page .channelId=${'missing'}></sync-channel-page>`);
        const root = shadow(page);
        const header = shadow(root.querySelector('sync-chat-header')!);
        const list = shadow(root.querySelector('sync-message-list')!);
        await failLoading();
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
        const stage = await fixture<TestEl>(html`
            <div id="load-stage" style="box-sizing:border-box;width:480px;height:560px;display:flex;flex-direction:column;background:var(--bg-primary);">
                <sync-channel-page .channelId=${CHANNEL_ID} style="flex:1;min-height:0;"></sync-channel-page>
            </div>
        `);
        await elementUpdated(stage);
        const page = stage.querySelector('sync-channel-page');
        if (page === null) throw new Error('channel page required');
        const root = shadow(page);
        const list = q(root, 'sync-message-list');
        if (list === null) throw new Error('message list required');
        const listRoot = shadow(list);
        seedSyncTranslations();
        await waitUntil(() => (listRoot.textContent ?? '').includes('Loading messages…'));
        const loadingBox = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT_LOADING,
            x: loadingBox.x,
            y: loadingBox.y,
            width: loadingBox.width,
            height: loadingBox.height,
        });
        await failLoading();
        await waitUntil(() => {
            const alert = q(listRoot, '[role="alert"]');
            return alert !== null && (alert.textContent ?? '').includes('Could not load messages: feed unavailable');
        });
        expect(q(listRoot, 'sync-message-bubble')).to.equal(null);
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
