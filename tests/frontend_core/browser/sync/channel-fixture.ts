import { fixture, fixtureCleanup, html, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { setViewport } from '@web/test-runner-commands';
import { channelMarkReadOp, channelTypingOp, channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { chatUiResource } from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import { callAcceptOp, callHangupOp, callInviteOp, callUiResource } from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import { threadsResource } from '../../../../apps/sync/ui/events/resources/threads.resource.js';
import {
    messagesEditOp,
    messagesDeleteOp,
    messagesPinOp,
    messagesReactOp,
    messagesResource,
    locateMessageOp,
    threadMessagesOp,
    messagesSendOp,
    messagesStoreSlice,
    messagesTranscribeAudioOp,
    messagesTranscribeCallOp,
    messagesTranscribeVideoOp,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import '../../../../apps/sync/ui/pages/sync-channel-page.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';

import {syncSupportPreviewsOp, syncSupportSearchOp} from '../../../../apps/sync/ui/events/resources/support.resource.js';

const FACTORIES = [
    syncSupportSearchOp,
    syncSupportPreviewsOp,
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
    locateMessageOp,
    threadMessagesOp,
    messagesStoreSlice,
    messagesSendOp,
    messagesEditOp,
    messagesDeleteOp,
    messagesPinOp,
    messagesReactOp,
    messagesTranscribeAudioOp,
    messagesTranscribeVideoOp,
    messagesTranscribeCallOp,
    platformFileCreateOp,
];

type ChannelOptions = {
    channelId: string;
    failure: string;
    locale?: 'ru' | 'en';
} & (
    | { pending: 'load'; unread: 0 }
    | { pending: 'read'; unread: number; messages: readonly object[] }
);

export function useChannel(options: ChannelOptions) {
    const requests: string[] = [];
    const realRequest = platformWs.request;
    let pending: { confirm(): void; reject(): void } | undefined;
    const channel = {
        channel_id: options.channelId,
        name: 'Команда',
        type: 'group',
        namespace: 'default',
        is_private: false,
        created_at: '2026-11-28T10:00:00Z',
        created_by_user_id: 'user-me',
        unread_count: options.unread,
    };

    function hold() {
        if (pending) throw new Error('Previous channel command still pending');
        return new Promise((resolve, reject) => {
            pending = {
                confirm: () => resolve({}),
                reject: () => reject(new WsTransportError(options.failure, 'unavailable')),
            };
        });
    }

    function take() {
        if (!pending) throw new Error('No pending channel command');
        const command = pending;
        pending = undefined;
        return command;
    }

    beforeEach(async () => {
        requests.length = 0;
        platformWs.request = ({ type }) => {
            requests.push(type);
            switch (type) {
                case 'sync/messages/list_requested':
                    return options.pending === 'load' ? hold()
                        : Promise.resolve({ items: options.messages, next_cursor: null, prev_cursor: null, has_more: false });
                case 'sync/messages/list_thread_requested':
                    return Promise.resolve({items: [], offset: 0, limit: 200, total: 0});
                case 'sync/channels/mark_read_requested':
                    return options.pending === 'read' ? hold() : Promise.resolve({});
                case 'sync/channels/list_requested':
                    return Promise.resolve({ items: [channel], total: 1, limit: 200, offset: 0 });
                case 'sync/company_members/list_requested':
                    return Promise.resolve({ items: [], total: 0, limit: 200, offset: 0 });
                default:
                    return Promise.reject(new WsTransportError(`unexpected command ${type}`, 'ws_stub'));
            }
        };
        await bootstrapLocalizedTestBus('sync', { factories: FACTORIES }, options.locale ?? 'en');
        await Promise.all([ensureTokensLoaded(), setViewport({ width: 520, height: 640 })]);
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        platformWs.request = realRequest;
        pending = undefined;
        fixtureCleanup();
    });

    async function mount() {
        const stage = await fixture<TestEl>(html`
            <div id=${options.pending + '-stage'} style="box-sizing:border-box;width:480px;height:560px;display:flex;flex-direction:column;background:var(--bg-primary);">
                <sync-channel-page .channelId=${options.channelId} style="flex:1;min-height:0;"></sync-channel-page>
            </div>
        `);
        await elementUpdated(stage);
        const page = qs(stage, 'sync-channel-page');
        const root = shadow(page);
        return { stage, page, root, list: qs(root, 'sync-message-list') };
    }

    return {
        channel,
        mount,
        requests,
        confirm: () => take().confirm(),
        async reject() {
            if (!pending) await waitUntil(() => !!pending);
            take().reject();
        },
    };
}
