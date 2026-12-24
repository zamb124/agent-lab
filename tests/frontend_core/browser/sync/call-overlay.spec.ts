import { setViewport } from '@web/test-runner-commands';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { setDefaultI18nNamespace } from '@platform/lib/utils/i18n-namespace.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, settleAnimations, shadow } from '../helpers/dom.js';
import { contrast } from '../helpers/contrast.js';
import { shot } from '../helpers/screenshot.js';
import { seedSyncTranslations } from './fixtures.js';
import {
    callAdminTransferOp, callEmployeeInviteOp, callHangupOp, callLinkCreateOp,
    callRecordingStartOp, callRecordingStopOp, callStatusOp, callTokenOp, callUiResource,
} from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import { callPrefsSlice } from '../../../../apps/sync/ui/events/resources/call-prefs.resource.js';
import {
    messagesLoadOlderOp, messagesSendOp, messagesStoreSlice,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import '../../../../apps/sync/ui/modals/sync-call-overlay-modal.js';
import type { SyncCallOverlayModal } from '../../../../apps/sync/ui/modals/sync-call-overlay-modal.js';

const realRequest = platformWs.request;
const realWrite = navigator.clipboard.writeText;
const channelId = 'channel';

function message(userId: string, body: string) {
    return {
        channel_id: channelId, message_id: userId, sent_at: '2026-11-28T12:00:00Z',
        sender: { user_id: userId, display_name: userId },
        contents: [{ type: 'text/plain', data: { body }, order: 0 }],
    };
}

async function overlay() {
    // Mount without a call ID so no media connection starts.
    const el = await fixture<SyncCallOverlayModal>(html`
        <sync-call-overlay-modal open .participantIdentity=${'me'} .channelId=${channelId}></sync-call-overlay-modal>
    `);
    el.callId = 'call';
    el._status = 'active';
    await elementUpdated(el);
    return el;
}

describe('Sync call overlay', () => {
    beforeEach(async () => {
        resetPlatformState();
        setDefaultI18nNamespace('sync');
        bootstrapTestBus({ factories: [
            callAdminTransferOp, callEmployeeInviteOp, callHangupOp, callLinkCreateOp,
            callRecordingStartOp, callRecordingStopOp, callStatusOp, callTokenOp, callUiResource,
            callPrefsSlice, messagesLoadOlderOp, messagesSendOp, messagesStoreSlice,
        ] });
        seedSyncTranslations();
        await ensureTokensLoaded();
    });

    afterEach(() => {
        fixtureCleanup();
        platformWs.request = realRequest;
        navigator.clipboard.writeText = realWrite;
        delete document.documentElement.dataset.theme;
    });

    for (const width of [390, 1440]) {
        it(`separates incoming and outgoing bubbles at ${width}px`, async () => {
            await setViewport({ width, height: 844 });
            const bus = getPlatformBus();
            bus.dispatch('sync/messages_store/initial_load_loaded', {
                channelId, result: { items: [
                    message('Анна', 'Привет!'), message('me', 'Привет!'), message('Борис', 'x'.repeat(150)),
                ] },
            });
            bus.dispatch('sync/call_ui/overlay_chat_set', { open: true });
            const el = await overlay();
            const list = qs(shadow(el), '.chat-list');
            await settleAnimations(qs(shadow(el), '.chat-panel'));
            await shot(qs(shadow(el), '.chat-panel'), `/tmp/sync-call-chat-${width}.png`);
            const incoming = qs(list, '.chat-item:first-of-type').getBoundingClientRect();
            const own = qs(list, '.chat-item.self').getBoundingClientRect();
            const long = qs(list, '.chat-item:last-of-type').getBoundingClientRect();
            expect(incoming.right).to.be.lessThan(own.left);
            expect(long.right).to.be.lessThan(own.right);
            expect(list.scrollWidth).to.equal(list.clientWidth);
        });
    }

    for (const [theme, width] of [['light', 1440], ['dark', 1440], ['light', 390]] as const) {
        it(`keeps devices readable in ${theme} mode at ${width}px`, async () => {
            await setViewport({ width, height: 844 });
            document.documentElement.dataset.theme = theme;
            const el = await overlay();
            el._deviceLists = {
                audioinput: [{ deviceId: 'audioinput', label: 'Microphone' }],
                videoinput: [{ deviceId: 'videoinput', label: 'Camera' }],
                audiooutput: [{ deviceId: 'audiooutput', label: 'Speaker' }],
            };
            el._activeDeviceId = kind => kind;
            el._moreMenuOpen = width === 390;
            el._devicesMenuOpen = true;
            await elementUpdated(el);
            await settleAnimations(qs(shadow(el), '.menu'));
            const fields = shadow(el).querySelectorAll('platform-field');
            expect(fields.length).to.be.at.least(2);
            for (const device of fields) expect(device.hasAttribute('on-media')).to.be.true;
            const field = shadow(qs(shadow(el), 'platform-field'));
            const pill = qs(shadow(qs(field, 'platform-field-shell')), 'fieldset');
            const control = shadow(qs(field, 'platform-field-enum'));
            const input = qs(control, 'input');
            input.focus();
            const popup = qs(control, 'platform-popover');
            await waitUntil(() => popup.matches(':popover-open'));
            const surface = qs(shadow(popup), '.surface');
            await settleAnimations(surface);
            const option = qs(control, '.enum-option--selected');
            await shot(qs(shadow(el), '.menu'), `/tmp/sync-call-menu-${theme}-${width}.png`);
            const text = getComputedStyle(option).color;
            expect(contrast(getComputedStyle(pill).borderTopColor, getComputedStyle(pill).backgroundColor)).to.be.at.least(3);
            expect(contrast(text, getComputedStyle(surface).backgroundColor)).to.be.at.least(4.5);
            expect(contrast(getComputedStyle(input).color, getComputedStyle(pill).backgroundColor)).to.be.at.least(4.5);
            expect(getComputedStyle(input).color).to.equal(text);
        });
    }

    for (const result of ['success', 'creation failure', 'clipboard failure']) {
        it(`shows one notification on link copy — ${result}`, async () => {
            const url = 'https://example.test/join';
            platformWs.request = async () => {
                if (result === 'creation failure') throw new WsTransportError('unavailable', 'unavailable');
                return { join_url: url };
            };
            const writes: string[] = [];
            navigator.clipboard.writeText = async text => {
                writes.push(text);
                if (result === 'clipboard failure') throw new Error('denied');
            };
            const el = await overlay();
            qs(shadow(el), 'button[title="Copy call link"]').click();
            const notifications = () => getPlatformBus().getState().notify.toasts;
            await waitUntil(() => notifications().length > 0);
            await elementUpdated(el);
            expect(writes).to.deep.equal(result === 'creation failure' ? [] : [url]);
            expect(notifications().map(item => item.i18n_key)).to.deep.equal([
                result === 'success' ? 'sync:call_overlay.toast_link_copied'
                    : result === 'creation failure' ? 'sync:calls.err_link_create' : 'sync:call_overlay.toast_copy_link_failed',
            ]);
        });
    }
});
