import { setPlatformFilesRouteSegment, clearPlatformFilesRouteSegment } from '@platform/lib/utils/platform-files-url.js';
import type { PlatformElapsedTime } from '@platform/lib/components/platform-elapsed-time.js';
import type { PlatformPriceChip } from '@platform/lib/components/platform-price-chip.js';
import { prices, signIn } from '../helpers/company-prices.js';
import { employeeFeedback, employeeState } from '../../../../apps/sync/ui/_helpers/employee-feedback.js';
import { verifiedPath } from '../../../../apps/sync/ui/_helpers/direct-call.js';
import { setViewport } from '@web/test-runner-commands';
import { CoreEvents, getPlatformBus } from '@platform/lib/events/index.js';
import { platformWs, WsTransportError } from '@platform/lib/events/effects/ws.effect.js';
import { fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { bootstrapLocalizedTestBus } from '../helpers/reset.js';
import { ensureTokensLoaded, qs, settleAnimations, shadow } from '../helpers/dom.js';
import { contrast } from '../helpers/contrast.js';
import { shot } from '../helpers/screenshot.js';
import { platformFileCreateOp } from '@platform/lib/events/factories/platform-file-create.js';
import { channelTypingOp, channelMarkReadOp, channelsResource } from '../../../../apps/sync/ui/events/resources/channels.resource.js';
import { companyMembersResource } from '../../../../apps/sync/ui/events/resources/members.resource.js';
import { SyncMessageComposer } from '../../../../apps/sync/ui/components/sync-message-composer.js';
import { messages, seedHistory } from './fixtures.js';
import {
    callAdminTransferOp, callEmployeeInviteOp, callHangupOp, callLinkCreateOp,
    callRecordingStartOp, callRecordingStopOp, callMediaOp, callDeviceOp, callTokenOp, callUiResource,
} from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import { callPrefsSlice } from '../../../../apps/sync/ui/events/resources/call-prefs.resource.js';
import {
    messagesResource, messagesEditOp, messagesSendOp, messagesStoreSlice,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import '../../../../apps/sync/ui/modals/sync-call-overlay-modal.js';
import type { SyncCallUiSlice } from '../../../../apps/sync/ui/events/sync.types.js';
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

function delayedPage() {
    let finish: (value: unknown) => void;
    const promise = new Promise<unknown>(resolve => { finish = resolve; });
    return {promise, resolve: (value: unknown) => finish(value)};
}

async function overlay() {
    // Mount without a call ID so no media connection starts.
    const el = await fixture<SyncCallOverlayModal>(html`
        <sync-call-overlay-modal open .participantIdentity=${'me'} .channelId=${channelId}></sync-call-overlay-modal>
    `);
    el.callId = 'call';
    el._status = 'active';
    await elementUpdated(el);
    // The test skips the media handshake that normally starts the clock.
    qs<PlatformElapsedTime>(shadow(el), 'platform-elapsed-time').startedAt = Date.now();
    return el;
}

describe('Sync call overlay', () => {
    async function setup(locale: string) {
        await bootstrapLocalizedTestBus('sync', { factories: [
            callAdminTransferOp, callEmployeeInviteOp, callHangupOp, callLinkCreateOp,
            callRecordingStartOp, callRecordingStopOp, callMediaOp, callDeviceOp, callTokenOp, callUiResource,
            callPrefsSlice, messagesResource, messagesSendOp, messagesStoreSlice, messagesEditOp,
            channelTypingOp, channelMarkReadOp, channelsResource, companyMembersResource, platformFileCreateOp,
        ] }, locale);
        await ensureTokensLoaded();
    }

    beforeEach(() => setup('en'));

    afterEach(() => {
        fixtureCleanup();
        clearPlatformFilesRouteSegment();
        platformWs.request = realRequest;
        navigator.clipboard.writeText = realWrite;
        delete document.documentElement.dataset.theme;
    });

    it('requires a complete non-relay pair on every transport before displaying P2P', () => {
        const path = (local: string, remote: string) => new Map([
            ['transport', {type: 'transport', selectedCandidatePairId: 'pair'}],
            ['pair', {type: 'candidate-pair', state: 'succeeded', localCandidateId: 'local', remoteCandidateId: 'remote'}],
            ['local', {type: 'local-candidate', candidateType: local}],
            ['remote', {type: 'remote-candidate', candidateType: remote}],
        ]);
        expect(verifiedPath(new Map())).to.equal(false);
        for (const left of ['host', 'srflx', 'prflx', 'relay', '', 'unknown']) {
            for (const right of ['host', 'srflx', 'prflx', 'relay', '', 'unknown']) {
                const expected = ['host', 'srflx', 'prflx'];
                expect(verifiedPath(path(left, right)), left + '/' + right).to.equal(expected.includes(left) && expected.includes(right));
            }
        }
        for (const key of ['local', 'remote', 'pair', 'transport']) {
            const report = path('host', 'host');
            report.delete(key);
            expect(verifiedPath(report), key).to.equal(false);
        }
        const incomplete = path('host', 'host');
        incomplete.set('other', {type: 'transport', selectedCandidatePairId: ''});
        expect(verifiedPath(incomplete)).to.equal(false);
        const failed = path('host', 'host');
        failed.set('pair', {type: 'candidate-pair', state: 'failed', localCandidateId: 'local', remoteCandidateId: 'remote'});
        expect(verifiedPath(failed)).to.equal(false);
    });

    it('recovers join on a cold open and never revives a meeting ended during load', () => {
        const bus = getPlatformBus();
        const active = () => (bus.getState().syncCallUi as SyncCallUiSlice).activeCallChannels[channelId];
        const page = {items: [{channel_id: channelId, active_call_id: 'started'}], total: 1};
        bus.dispatch('sync/channels/list_loaded', page);
        expect(active()?.call_id).to.equal('started');
        bus.dispatch('sync/channels/list_requested', {});
        bus.dispatch('sync/call/ended', {call_id: 'started', channel_id: channelId});
        bus.dispatch('sync/channels/list_loaded', page);
        expect(active()).to.equal(undefined);
        bus.dispatch('sync/channels/list_requested', {});
        bus.dispatch('sync/call/incoming', {call_id: 'next', channel_id: channelId});
        bus.dispatch('sync/channels/list_loaded', page);
        expect(active()?.call_id).to.equal('next');
        bus.dispatch('sync/context/company_cleared', {});
        expect(active()).to.equal(undefined);
    });

    it('isolates delayed recording and end events by meeting and recording', async () => {
        const bus = getPlatformBus();
        const call = {call_id: 'current', channel_id: channelId};
        bus.dispatch('sync/call_ui/overlay_opened', call);
        const now = {...call, recording_id: 'new'};
        bus.dispatch('sync/call/recording_started', now);
        bus.dispatch('sync/call/recording_failed', {...call, recording_id: 'previous'});
        bus.dispatch('sync/call/recording_stopped', {...now, call_id: 'other'});
        bus.dispatch('sync/call/ended', {...call, call_id: 'other'});
        const state = () => bus.getState().syncCallUi as SyncCallUiSlice;
        expect(state().recordingStatus).to.equal('recording');
        expect(state().activeCallChannels[channelId]?.call_id).to.equal('current');
        bus.dispatch('sync/call/recording_stopped', now);
        expect(state().recordingStatus).to.equal('idle');
        bus.dispatch('sync/call/ended', call);
        expect(state().activeCallChannels[channelId]).to.equal(undefined);
    });

    for (const [width, theme] of [[320, 'light'], [390, 'dark'], [1440, 'dark']] as const) {
        it(`shows the current media route with an accessible live hint at ${width}px`, async function () {
            this.timeout(15000);
            platformWs.request = async () => prices('Альфа', '0');
            signIn('Альфа');
            await setViewport({width, height: 720});
            document.documentElement.dataset.theme = theme;
            const bus = getPlatformBus();
            bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'call', channel_id: channelId});
            const el = await overlay();
            const header = qs(shadow(el), '.header');
            const room = shadow(qs(header, 'platform-price-chip[action=room]'));
            await waitUntil(() => qs(room, 'button').dataset.mode === 'paid');
            const indicator = shadow(qs(header, 'sync-call-route'));
            const trigger = qs(indicator, 'button');
            const hint = shadow(qs(indicator, 'platform-help-hint'));
            trigger.focus();
            await waitUntil(() => !!hint.querySelector('[role=tooltip]:popover-open'));
            const status = qs(indicator, '[role=status]');
            let previousIcon = '';
            for (const [route, icon, text] of [
                ['waiting', 'circular-connection', 'directly'],
                ['connecting', 'circular-connection', 'directly'],
                ['direct', 'link', 'directly'],
                ['switching', 'circular-connection', 'Moving'],
                ['sfu', 'server', 'recording'],
                ['reconnecting', 'circular-connection', 'Restoring'],
                ['sfu', 'server', 'recording'],
            ] as const) {
                bus.dispatch('sync/call_ui/media_route_set', {call_id: 'call', route});
                await waitUntil(() => trigger.dataset.route === route);
                expect(indicator.activeElement).to.equal(trigger);
                expect(qs(trigger, 'platform-icon').getAttribute('name')).to.equal(icon);
                expect(trigger.getAttribute('aria-description')).to.include(text);
                expect(trigger.getAttribute('aria-label')).to.include(status.textContent);
                expect(status.textContent?.trim().length).to.be.greaterThan(0);
                const bubble = qs(hint, '[role=tooltip]');
                await waitUntil(() => bubble.textContent?.includes(text) === true);
                expect(bubble.matches(':popover-open')).to.be.true;
                expect(header.scrollWidth).to.equal(header.clientWidth);
                expect(qs(room, 'button').dataset.mode).to.equal('paid');
                const bounds = trigger.getBoundingClientRect();
                expect(qs(room, 'button').getBoundingClientRect().right).to.be.at.most(bounds.left);
                expect(Math.min(bounds.height, bounds.width)).to.be.at.least(44);
                if (icon === 'link' || icon === 'server') {
                    expect(trigger.getAttribute('aria-label')).to.include(icon === 'link' ? 'P2P' : 'SFU');
                    if (icon !== previousIcon) {
                        await settleAnimations(header);
                        await shot(header, `/tmp/sync-route-${route}-${width}.png`);
                    }
                }
                previousIcon = icon;
            }
            bus.dispatch('sync/call_ui/media_route_set', {call_id: 'another', route: 'direct'});
            bus.dispatch('sync/call_ui/media_route_set', {call_id: 'call', route: 'invalid'});
            await elementUpdated(el);
            expect(trigger.dataset.route).to.equal('sfu');
            bus.dispatch('sync/call_ui/overlay_closed', {});
            expect((bus.getState().syncCallUi as SyncCallUiSlice).mediaRoute).to.equal('connecting');
        });
    }

    it('keeps new messages and edits and never revives a deleted message during cold load', async () => {
        const bus = getPlatformBus();
        const snap = message('Мария', 'Первый');
        const removed = message('Олег', 'Удалено');
        const fresh = {...message('Лена', 'Новое'), sent_at: '2026-12-01T12:00:00Z'};
        const requests: ((page: unknown) => void)[] = [];
        platformWs.request = () => new Promise(resolve => requests.push(resolve));
        const first = bus.dispatch('sync/messages/requested', {channel_id: channelId, limit: 50});
        const second = bus.dispatch('sync/messages/requested', {channel_id: channelId, limit: 50});
        await waitUntil(() => requests.length === 2);
        const [staleReply, latest] = requests;
        if (!first || !second || !staleReply || !latest) throw new Error('Both requests must reach the transport');
        bus.dispatch('sync/message/created', fresh);
        bus.dispatch('sync/message/created', {...message('Ира', 'Ответ в треде'), thread_id: 'thread'});
        bus.dispatch('sync/message/updated', message('Мария', 'Изменено'));
        bus.dispatch('sync/message/deleted', {channel_id: channelId, message_id: 'Олег'});
        bus.dispatch('sync/message/updated', message('За пределами страницы', 'Невидимое'));
        latest({items: [snap, removed, fresh]});
        await waitUntil(() => messages()[channelId]?.loadedId === second.id);
        const finished = new Promise<void>(resolve => {
            const off = bus.subscribeType('sync/messages/succeeded', event => {
                if (event.meta.causation_id === first.id) {
                    off();
                    resolve();
                }
            });
        });
        staleReply({items: [removed]});
        await finished;
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'call', channel_id: channelId});
        bus.dispatch('sync/call_ui/overlay_chat_set', {open: true});
        const el = await overlay();
        expect([...shadow(el).querySelectorAll('.chat-text')].map(e => e.textContent))
            .to.deep.equal(['Изменено', 'Новое']);
    });

    it('only accepts private, known feedback for the same device, room and failed attempt', () => {
        const id = 'a'.repeat(32);
        const packet = (code: string, to = 'sender') => new TextEncoder().encode(JSON.stringify({id, code, to}));
        const code = 'billing_balance_blocked';
        const feedback = employeeFeedback(packet(code), 'sender');
        expect(feedback).to.deep.equal({id, code});
        expect(employeeFeedback(packet(code, 'another'), 'sender')).to.equal(undefined);
        expect(employeeFeedback(packet('html or arbitrary text'), 'sender')).to.equal(undefined);
        expect(employeeFeedback(new Uint8Array(257), 'sender')).to.equal(undefined);
        expect(employeeFeedback(new Uint8Array([0xff]), 'sender')).to.equal(undefined);
        const state = (phase: string, ref = id) => JSON.stringify({
            kind: 'flow_employee', phase, speaker: '', call_id: 'call', failure_id: ref, billingError: code,
        });
        expect(employeeState(state('failed'), 'call')?.billingError).to.equal(undefined);
        expect(employeeState(state('failed'), 'other', feedback)).to.equal(null);
        expect(employeeState(state('failed', 'b'.repeat(32)), 'call', feedback)?.billingError).to.equal(undefined);
        expect(employeeState(state('listening'), 'call', feedback)?.billingError).to.equal(undefined);
        expect(employeeState(state('failed'), 'call', feedback)?.billingError).to.equal(code);
        expect(employeeState(state('undelivered'), 'call', feedback)?.billingError).to.equal(code);
    });

    for (const locale of ['ru', 'en']) {
        it('explains a denied voice request on the requester tile in ' + locale, async function () {
            this.timeout(15000);
            if (locale !== 'en') await setup(locale);
            const el = await overlay();
            const tile = {isLocal: false, track: null, micMuted: false, isScreen: false, participantIdentity: 'Lara'};
            const id = 'a'.repeat(32);
            const metadata = JSON.stringify({kind: 'flow_employee', phase: 'failed', speaker: '', call_id: 'call', failure_id: id});
            for (const width of [320, 390, 1440]) {
                await setViewport({width, height: width === 320 ? 568 : 800});
                for (const [code, reason] of [
                    ['billing_balance_blocked', locale === 'ru' ? 'Недостаточно средств на балансе компании' : 'Insufficient company balance'],
                    ['billing_limit_exceeded', locale === 'ru' ? 'Достигнут лимит расходов' : 'Spending limit reached'],
                ] as const) {
                    el._tiles = [
                        {...tile, employee: employeeState(metadata, 'call', {id, code})},
                        {...tile, participantIdentity: 'other', employee: employeeState(metadata, 'call')},
                        {...tile, participantIdentity: 'me', isLocal: true, employee: null},
                    ];
                    await elementUpdated(el);
                    const root = shadow(el);
                    const own = qs(root, '[data-tile-key="Lara"]');
                    const avatar = qs(own, '.employee-body .avatar');
                    expect(getComputedStyle(avatar).borderRadius).to.equal('28%');
                    const label = qs(own, '.employee-phase[role=status]');
                    expect(label.getAttribute('aria-label')).to.equal(reason);
                    expect(label.textContent?.trim()).to.equal(reason);
                    expect(qs(root, '[data-tile-key="other"] .employee-phase').textContent?.trim())
                        .to.equal(locale === 'ru' ? 'Ответ не получен' : 'No reply received');
                    const text = qs(label, 'span');
                    expect(text.scrollWidth).to.be.at.most(text.clientWidth + 1);
                    expect(text.getBoundingClientRect().bottom).to.be.at.most(qs(own, '.employee-actions').getBoundingClientRect().top);
                    expect(own.scrollHeight).to.be.at.most(own.clientHeight + 1);
                    if (code === 'billing_balance_blocked') await shot(own, '/tmp/sync-lara-' + locale + '-' + width + '.png');
                }
            }
        });
    }

    it('keeps screen sharing actions square and separated on narrow screens', async () => {
        await setViewport({width: 320, height: 568});
        const el = await overlay();
        el._screenOn = true;
        await elementUpdated(el);
        const row = qs(shadow(el), '.local-share-pip-actions');
        const stop = qs(row, 'button:first-child').getBoundingClientRect();
        const hide = qs(row, 'button:last-child').getBoundingClientRect();
        expect(stop.height).to.be.at.least(44);
        expect(stop.width).to.equal(stop.height);
        expect(hide.width).to.equal(stop.width);
        expect(hide.top).to.equal(stop.top);
        expect(hide.left - stop.right).to.be.at.least(4);
        expect(row.scrollWidth).to.equal(row.clientWidth);
    });

    it('shows live participation, prices a pinned note as STT and restricts guests', async () => {
        await setViewport({width: 320, height: 568});
        platformWs.request = async () => prices('Альфа', '0');
        signIn('Альфа');
        const el = await overlay();
        const root = shadow(el);
        const tile = {isLocal: false, track: null, micMuted: false, isScreen: false, participantIdentity: 'Lara'};
        const listening = async (takingNote: boolean, speaker = 'me') => {
            const metadata = JSON.stringify({
                kind: 'flow_employee', phase: 'listening', speaker, call_id: 'call', taking_note: takingNote,
            });
            el._tiles = [{...tile, employee: employeeState(metadata, 'call')}];
            await elementUpdated(el);
        };
        const chip = () => qs<PlatformPriceChip>(root, '.employee-actions platform-price-chip');
        const participation = qs<PlatformPriceChip>(root, '.header platform-price-chip[action=room]');
        await waitUntil(() => qs(shadow(participation), 'button').dataset.mode === 'paid');
        await listening(false);
        expect(chip().action).to.equal('employee');
        await listening(true);
        expect(chip().action).to.equal('stt');
        await waitUntil(() => qs(shadow(chip()), 'button').dataset.mode === 'free');
        await listening(true, 'another');
        expect(root.querySelector('.employee-actions platform-price-chip')).to.equal(null);
        el.participantIdentity = 'guest:01234567:Visitor';
        await elementUpdated(el);
        expect(participation.restricted).to.equal(true);
        expect(shadow(participation).querySelector('.payer')).to.equal(null);
    });

    it('shows guest recording status separately from ongoing speech and updates the administrator', async () => {
        const bus = getPlatformBus();
        const el = await overlay();
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'call', channel_id: channelId});
        const state = () => bus.getState().syncCallUi as SyncCallUiSlice;
        el._readRoomStatus(JSON.stringify({admin: 'first', recording_id: null}));
        await elementUpdated(el);
        expect(el._adminUserId()).to.equal('first');
        expect(shadow(el).querySelector('.recording-dot')).to.equal(null);
        el._readRoomStatus(JSON.stringify({admin: 'second', recording_id: 'capture'}));
        await elementUpdated(el);
        expect(el._adminUserId()).to.equal('second');
        expect(state().recordingId).to.equal('capture');
        expect(shadow(el).querySelector('.recording-dot')).to.exist;
        bus.dispatch('sync/call_ui/room_status_set', {call_id: 'old', admin: 'first', recording_id: null});
        expect(state().recordingStatus).to.equal('recording');
        el._readRoomStatus(JSON.stringify({admin: 'second', recording_id: null}));
        await elementUpdated(el);
        expect(state().recordingStatus).to.equal('idle');
        expect(state().recordingId).to.equal(null);
        expect(shadow(el).querySelector('.recording-dot')).to.equal(null);
    });

    it('renders file-only and mixed messages without overflow and opens a single platform file', async () => {
        await setViewport({width: 320, height: 640});
        setPlatformFilesRouteSegment('sync');
        const bus = getPlatformBus();
        const data = {
            file_id: 'file-123', file_size: 24600, content_type: 'application/pdf',
            original_name: 'Отчёт по встрече ' + 'X'.repeat(100) + '.pdf',
        };
        const file = {type: 'file/document', data, order: 0};
        const mixed = message('me', 'Вместе');
        await seedHistory(channelId, {items: [
            {...message('Саша', ''), contents: [file]},
            {...mixed, contents: [...mixed.contents, {...file, order: 1}]},
        ]});
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'call', channel_id: channelId});
        bus.dispatch('sync/call_ui/overlay_chat_set', {open: true});
        const el = await overlay();
        const list = qs(shadow(el), '.chat-list');
        await settleAnimations(qs(shadow(el), '.chat-panel'));
        const items = list.querySelectorAll('sync-message-file');
        expect(items).to.have.length(2);
        expect(list.scrollWidth).to.equal(list.clientWidth);
        const first = shadow(qs(list, 'sync-message-file'));
        expect(qs(first, '.name').textContent).to.equal(data.original_name);
        const link = qs(first, 'a');
        expect(link.getAttribute('download')).to.equal(data.original_name);
        expect(link.getAttribute('href')).to.equal('/sync/api/v1/files/download/file-123');
        expect(link.getBoundingClientRect().width).to.be.at.least(44);
        const opened: unknown[] = [];
        list.addEventListener('platform-document-request', event => {
            if (!(event instanceof CustomEvent)) throw new Error('Document details required');
            event.preventDefault();
            opened.push(event.detail);
        });
        qs(first, 'button').click();
        expect(opened).to.deep.equal([{fileId: data.file_id, name: data.original_name}]);
        await shot(qs(shadow(el), '.chat-panel'), '/tmp/sync-call-attachments-320.png');
    });

    it('replays edits, deletes, reactions and status over the older page without reordering newer rows', async () => {
        const bus = getPlatformBus();
        const latest = message('latest', 'Последнее');
        await seedHistory(channelId, {items: [latest], next_cursor: 'cursor'});
        const pending = delayedPage();
        platformWs.request = () => pending.promise;
        const request = bus.dispatch('sync/messages/requested', {channel_id: channelId, before: 'cursor', limit: 50});
        if (!request) throw new Error('Request required');
        const original = message('old', 'Устаревшее');
        const gone = message('deleted', 'Удалено');
        bus.dispatch('sync/message/updated', message('old', 'Новая версия'));
        const reactions = [{emoji: '👍', count: 2}];
        bus.dispatch('sync/message/reaction_changed', {channel_id: channelId, message_id: 'old', reactions});
        bus.dispatch('sync/message/status_changed', {channel_id: channelId, message_id: 'old', status: 'read'});
        bus.dispatch('sync/message/deleted', gone);
        bus.dispatch('sync/message/updated', gone);
        bus.dispatch('sync/message/created', message('live', 'Только что'));
        pending.resolve({items: [original, gone, latest], next_cursor: null});
        await waitUntil(() => messages()[channelId]?.loadedId === request.id);
        const data = messages()[channelId];
        expect(data?.items.map(item => item.message_id)).to.deep.equal(['old', 'latest', 'live']);
        expect(data?.items[0]).to.deep.include({reactions, status: 'read', contents: message('old', 'Новая версия').contents});
        expect(data?.page).to.equal(null);
        expect(data?.pagination.oldestCursor).to.equal(null);
    });

    it('recovers missed messages on reconnect and discards older page replies superseded by refresh', async () => {
        const bus = getPlatformBus();
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'call', channel_id: channelId});
        bus.dispatch('sync/call_ui/overlay_chat_set', {open: true});
        await seedHistory(channelId, {items: [message('before', 'До разрыва')], next_cursor: 'old'});
        const el = await overlay();
        const list = qs(shadow(el), '.chat-list');
        const older = delayedPage();
        const reload = delayedPage();
        const requests: unknown[] = [];
        platformWs.request = opts => {
            requests.push(opts.payload);
            return requests.length === 1 ? older.promise : reload.promise;
        };
        const inflight = el._loadOlderChat();
        await waitUntil(() => requests.length === 1);
        bus.dispatch(CoreEvents.WS_CONNECTED, {});
        bus.dispatch(CoreEvents.WS_CONNECTED, {});
        expect(el.isConnected).to.equal(true);
        expect(el.channelId).to.equal(channelId);
        await waitUntil(() => requests.length === 2);
        expect(messages()[channelId]?.page?.older).to.equal(false);
        reload.resolve({items: [message('new', 'После разрыва')]});
        await waitUntil(() => list.querySelector('.chat-text')?.textContent === 'После разрыва');
        older.resolve({items: [message('stale', 'Удалено на другом устройстве')], next_cursor: 'obsolete'});
        await inflight;
        await elementUpdated(el);
        expect(requests).to.deep.equal([{channel_id: channelId, limit: 50, before: 'old'}, {channel_id: channelId, limit: 50}]);
        expect(messages()[channelId]?.pagination.oldestCursor).to.equal(null);
        expect([...list.querySelectorAll('.chat-text')].map(item => item.textContent)).to.deep.equal(['После разрыва']);
    });

    it('keeps the chat on a failed refresh and retries in place without re-sending a message', async () => {
        const bus = getPlatformBus();
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'call', channel_id: channelId});
        bus.dispatch('sync/call_ui/overlay_chat_set', {open: true});
        await seedHistory(channelId, {items: [message('before', 'На экране')]});
        const el = await overlay();
        const requests: string[] = [];
        platformWs.request = async opts => {
            requests.push(opts.type);
            if (requests.length === 1) throw new WsTransportError('offline', 'unavailable');
            return {items: [message('after', 'Актуально')]};
        };
        bus.dispatch(CoreEvents.WS_CONNECTED, {});
        const list = qs(shadow(el), '.chat-list');
        await waitUntil(() => !!list.querySelector('[role=alert]'));
        expect(qs(list, '.chat-text').textContent).to.equal('На экране');
        expect(qs(list, '[role=alert]').textContent).to.include('offline');
        qs(list, '.chat-retry').click();
        await waitUntil(() => list.querySelector('.chat-text')?.textContent === 'Актуально');
        expect(list.querySelector('[role=alert]')).to.equal(null);
        expect(requests).to.deep.equal(['sync/messages/list_requested', 'sync/messages/list_requested']);
    });

    it('reconciles lost receipts from history without merging equal text or a different sender', async () => {
        const bus = getPlatformBus();
        const own = {...message('me', 'Повтор'), local_id: 'accepted', message_id: 'server-id'};
        const peer = {...message('peer', 'Повтор'), local_id: 'unsent'};
        for (const local_id of ['accepted', 'unsent']) {
            bus.dispatch('sync/messages_store/optimistic_added', {
                channelId, item: {...own, message_id: local_id, local_id},
            });
            bus.dispatch('sync/messages_store/optimistic_failed', {channelId, localId: local_id, message: 'timeout'});
        }
        await seedHistory(channelId, {items: [own, peer]});
        bus.dispatch('sync/messages_store/optimistic_failed', {channelId, localId: 'accepted', message: 'late'});
        bus.dispatch('sync/messages_store/send_confirmed', {message: own, localId: 'accepted'});
        expect(Object.keys(messages()[channelId]!.pendingByLocalId)).to.deep.equal(['unsent']);
        expect(messages()[channelId]!.items.map(item => item.message_id)).to.deep.equal(['server-id', 'peer']);
        bus.dispatch('sync/call_ui/overlay_chat_set', {open: true});
        const el = await overlay();
        expect(shadow(el).querySelectorAll('.chat-item')).to.have.length(3);
        expect(shadow(qs(shadow(el), 'sync-message-delivery')).querySelector('[role=alert]')).to.exist;
    });

    it('matches echoes by sender and ignores every late result after switching company', async () => {
        const bus = getPlatformBus();
        await seedHistory(channelId, {items: [], next_cursor: 'old'});
        const own = {...message('me', 'Моё'), local_id: 'same'};
        bus.dispatch('sync/messages_store/optimistic_added', {channelId, item: own});
        bus.dispatch('sync/message/created', {...message('peer', 'Чужое'), local_id: 'same'});
        expect(messages()[channelId]?.pendingByLocalId.same?._pending).to.equal(true);
        const pending = delayedPage();
        platformWs.request = () => pending.promise;
        const el = await overlay();
        const inflight = el._reloadChat();
        expect(messages()[channelId]?.page).to.exist;
        bus.dispatch('sync/context/company_cleared', {});
        pending.resolve({items: [own]});
        expect(await inflight).to.equal(false);
        bus.dispatch('sync/messages_store/send_confirmed', {message: own, localId: 'same'});
        bus.dispatch('sync/messages_store/optimistic_failed', {channelId, localId: 'same', message: 'late'});
        expect(messages()).to.deep.equal({});
    });

    it('preserves the operator draft and requests review when a new message races the decision', async () => {
        const editor = await fixture<SyncMessageComposer>(html`
            <sync-message-composer .channelId=${channelId} thread-id="ticket" .operatorAfter=${'first'}></sync-message-composer>`);
        editor._draft = 'This is resolved';
        await elementUpdated(editor);
        const root = shadow(editor);
        expect(root.querySelector('.decisions .resolve')).to.exist;
        editor.operatorAfter = 'newer';
        await elementUpdated(editor);
        expect(root.querySelector('.decisions')).to.be.null;
        expect(editor._draft).to.equal('This is resolved');
        root.querySelector<HTMLElement>('.reviewed')!.click();
        await elementUpdated(editor);
        expect(root.querySelector('.decisions .resolve')).to.exist;
        expect(root.querySelector('.decisions .wait')).to.exist;
        expect(editor._draft).to.equal('This is resolved');
    });

    it('includes the source service only on request, preserving the editable draft', async () => {
        const editor = await fixture<SyncMessageComposer>(html`
            <sync-message-composer .channelId=${channelId} .supportService=${'Wiki'}></sync-message-composer>
        `);
        editor._draft = 'Page access';
        await elementUpdated(editor);
        const root = shadow(editor);
        const include = qs(root, '.include-service');
        expect(include.textContent).to.contain('Wiki');
        expect(editor._draft).to.equal('Page access');
        if (!(include instanceof HTMLElement)) throw new Error('Missing button');
        include.click();
        await elementUpdated(editor);
        expect(editor._draft).to.equal('Service — Wiki\nPage access');
        expect(root.querySelector('.include-service') === null).to.equal(true);
        editor._draft = 'Page access';
        await elementUpdated(editor);
        expect(qs(root, '.include-service').textContent).to.contain('Wiki');
    });

    it('isolates channel, thread and meeting drafts, and purges them on company change', async () => {
        const bus = getPlatformBus();
        const editor = await fixture<SyncMessageComposer>(html`
            <sync-message-composer .channelId=${channelId}></sync-message-composer>
        `);
        const input = qs(shadow(editor), 'textarea');
        if (!(input instanceof HTMLTextAreaElement)) throw new Error('Missing input');
        const change = async (id: string, thread = '', call = '') => {
            editor.channelId = id;
            editor.threadId = thread;
            editor.callId = call;
            await elementUpdated(editor);
            return input.value;
        };
        editor._draft = 'Для первого диалога';
        editor._attachments = [{file_id: 'doc', original_name: 'План.pdf', content_type: 'application/pdf'}];
        await elementUpdated(editor);
        input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
        expect(editor._draft).to.equal('Для первого диалога');
        expect(await change('next')).to.equal('');
        expect(editor._attachments).to.have.length(0);
        editor._draft = 'Второй диалог';
        expect(await change(channelId, 'thread')).to.equal('');
        editor._draft = 'Обсуждение';
        expect(await change(channelId, '', 'meeting')).to.equal('');
        editor._draft = 'Звонок';
        expect(await change(channelId)).to.equal('Для первого диалога');
        expect(editor._attachments.map(a => a.file_id)).to.deep.equal(['doc']);
        expect(await change(channelId, 'thread')).to.equal('Обсуждение');
        expect(await change('next')).to.equal('Второй диалог');
        expect(await change(channelId, '', 'meeting')).to.equal('Звонок');
        bus.dispatch('sync/call_ui/overlay_closed', {});
        await elementUpdated(editor);
        expect(input.value).to.equal('');
        expect(await change(channelId)).to.equal('Для первого диалога');
        bus.dispatch('sync/context/company_cleared', {});
        await elementUpdated(editor);
        expect(input.value).to.equal('');
        expect(editor._attachments).to.have.length(0);
        expect(await change('next')).to.equal('');
        expect(await change(channelId, 'thread')).to.equal('');
    });

    it('preserves the original attachment, call draft and normal draft when editing a caption', async () => {
        const bus = getPlatformBus();
        const source = message('me', 'Подпись');
        const attachment = {order: 1, type: 'file/document', data: {file_id: 'file-id', original_name: 'Документ'}};
        await seedHistory(channelId, {items: [{...source, contents: [...source.contents, attachment]}]});
        const main = await fixture<SyncMessageComposer>(html`<sync-message-composer .channelId=${channelId}></sync-message-composer>`);
        const call = await fixture<SyncMessageComposer>(html`<sync-message-composer .channelId=${channelId} call-id="meeting"></sync-message-composer>`);
        main._draft = 'Ещё не отправлено';
        call._draft = 'Звонок';
        bus.dispatch('sync/messages_store/edit_mode_set', {messageId: source.message_id});
        await Promise.all([elementUpdated(main), elementUpdated(call)]);
        expect(main._draft).to.equal('Подпись');
        expect(call._draft).to.equal('Звонок');
        expect(shadow(call).querySelector('.mode-bar')).to.equal(null);
        main._draft = 'Исправлено';
        const requests: unknown[] = [];
        platformWs.request = async ({type, payload}) => {
            requests.push({type, payload});
            return source;
        };
        await main._send();
        await elementUpdated(main);
        expect(main._draft).to.equal('Ещё не отправлено');
        expect(requests).to.deep.equal([{type: 'sync/messages/edit_requested', payload: {
            channel_id: channelId, message_id: 'me',
            body: {contents: [...message('me', 'Исправлено').contents, attachment]},
        }}]);
    });

    it('loads a cold chat exactly once and opens at the latest message', async () => {
        const requests: unknown[] = [];
        platformWs.request = async opts => {
            if (opts.type !== 'sync/messages/list_requested') throw new Error(opts.type);
            requests.push(opts.payload);
            return {items: Array.from({length: 35}, (_, i) => message(String(i).padStart(2, '0'), 'Текст ' + i))};
        };
        getPlatformBus().dispatch('sync/call_ui/overlay_chat_set', {open: true});
        const el = await overlay();
        const list = qs(shadow(el), '.chat-list');
        await waitUntil(() => list.querySelectorAll('.chat-item').length === 35);
        expect(requests).to.deep.equal([{channel_id: channelId, limit: 50}]);
        expect(list.scrollHeight).to.be.greaterThan(list.clientHeight);
        expect(list.scrollHeight - list.scrollTop - list.clientHeight).to.be.at.most(1);
        expect(list.querySelector('.chat-item:last-of-type .chat-text')?.textContent).to.equal('Текст 34');
    });

    it('renders persisted and live peer receipts in order and never acknowledges from a minimized call', async () => {
        const bus = getPlatformBus();
        const seen: unknown[] = [];
        const at = '2026-11-28T12:00:00Z';
        bus.dispatch(CoreEvents.AUTH_USER_LOADED, {user: {user_id: 'me', name: 'Me', company_id: 'acme'}});
        bus.dispatch('sync/channels/list_loaded', {items: [{
            channel_id: channelId, type: 'direct', is_private: true, namespace: 'default',
            created_by_user_id: 'me', created_at: at, peer_last_read_at: at, peer_last_read_message_id: 'a',
        }], total: 1, limit: 50, offset: 0});
        const row = (id: string) => ({...message('me', id), status: 'sent', message_id: id});
        await seedHistory(channelId, {items: [row('b'), row('a')]});
        platformWs.request = async ({type, payload}) => {
            if (type !== 'sync/channels/mark_read_requested') throw new Error(type);
            seen.push(payload);
            return {};
        };
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'call', channel_id: channelId});
        bus.dispatch('sync/call_ui/overlay_chat_set', {open: true});
        const el = await overlay();
        const root = shadow(el);
        await waitUntil(() => seen.length === 1);
        const icons = () => [...root.querySelectorAll('.chat-time [role=img]')].map(icon => icon.getAttribute('aria-label'));
        expect(icons()).to.deep.equal(['Read', 'Sent']);
        const receipt = (id: string) => bus.dispatch('sync/channel/read_updated', {
            channel_id: channelId, message_id: id, reader_user_id: 'peer', read_at: at,
        });
        receipt('b');
        receipt('a');
        await waitUntil(() => icons()[1] === 'Read');
        bus.dispatch('sync/call_ui/overlay_minimized', {});
        await elementUpdated(el);
        bus.dispatch('sync/message/created', {...message('peer', 'Скрыто'), message_id: 'c'});
        await elementUpdated(el);
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        expect(seen).to.deep.equal([{channel_id: channelId, through_message_id: 'b'}]);
        expect(icons()).to.deep.equal(['Read', 'Read']);
        bus.dispatch('sync/call_ui/overlay_expanded', {});
        await waitUntil(() => seen.length === 2);
        expect(seen[1]).to.deep.equal({channel_id: channelId, through_message_id: 'c'});
    });

    it('keeps the reader in place, counts new arrivals once and follows messages after jumping', async () => {
        await setViewport({width: 390, height: 690});
        const bus = getPlatformBus();
        const items = Array.from({length: 35}, (_, index) => message(String(index), 'Строка ' + index));
        await seedHistory(channelId, {items});
        bus.dispatch('sync/call_ui/overlay_chat_set', {open: true});
        const el = await overlay();
        const root = shadow(el);
        const list = qs(root, '.chat-list');
        const atEnd = () => list.scrollHeight - list.scrollTop - list.clientHeight <= 1;
        await waitUntil(atEnd);
        expect(root.querySelector('.unread-jump')).to.equal(null);
        list.scrollTop = 350;
        await waitUntil(() => !!root.querySelector('.unread-jump'));
        expect(qs(root, '.unread-jump').getAttribute('aria-label')).to.equal('Jump to latest');
        const position = list.scrollTop;
        for (const id of ['one', 'one', 'two']) {
            bus.dispatch('sync/message/created', message(id, 'Позже ' + id));
        }
        bus.dispatch('sync/message/created', {...message('reply', 'В ветке'), thread_id: 'thread'});
        await waitUntil(() => root.querySelector('.unread-jump span')?.textContent === '2');
        expect(list.scrollTop).to.equal(position);
        bus.dispatch('sync/message/deleted', {channel_id: channelId, message_id: 'two'});
        await waitUntil(() => root.querySelector('.unread-jump span')?.textContent === '1');
        const jump = qs(root, '.unread-jump');
        const box = jump.getBoundingClientRect();
        expect(Math.min(box.width, box.height)).to.be.at.least(44);
        expect(box.bottom).to.be.at.most(list.getBoundingClientRect().top);
        expect(box.right).to.be.at.most(qs(root, '.chat-close').getBoundingClientRect().left);
        const header = qs(root, '.chat-header');
        expect(header.scrollWidth).to.equal(header.clientWidth);
        await shot(qs(root, '.chat-panel'), '/tmp/sync-call-unread-390.png');
        jump.click();
        await waitUntil(() => atEnd() && !root.querySelector('.unread-jump'), undefined, {timeout: 2000});
        bus.dispatch('sync/message/created', message('three', 'Следующее сообщение'));
        await elementUpdated(el);
        await waitUntil(atEnd);
    });

    it('sends one command per attempt, keeps the same id and call, and handles a late confirmation', async () => {
        getPlatformBus().dispatch('sync/call_ui/overlay_chat_set', {open: true});
        await seedHistory(channelId, {items: []});
        const el = await overlay();
        const sends: unknown[] = [];
        const delivered = message('me', 'Привет');
        platformWs.request = async opts => {
            if (opts.type !== 'sync/messages/send_requested') throw new Error(opts.type);
            sends.push(opts.payload);
            if (sends.length === 1) throw new WsTransportError('unavailable', 'unavailable');
            return delivered;
        };
        const editor = qs(shadow(el), 'sync-message-composer');
        if (!(editor instanceof SyncMessageComposer)) throw new Error('shared composer required');
        editor._draft = ' Привет ';
        editor._onKeyDown(new KeyboardEvent('keydown', {key: 'Enter', isComposing: true}));
        expect(editor._draft).to.equal(' Привет ');
        await Promise.all([editor._send(), editor._send()]);
        await elementUpdated(el);
        expect(sends).to.have.length(1);
        const first = sends[0] as {channel_id: string; body: {local_id: string; call_id: string; contents: unknown[]}};
        expect(first.channel_id).to.equal(channelId);
        expect(first.body.call_id).to.equal('call');
        expect(first.body.contents).to.deep.equal(delivered.contents);
        expect(first.body.local_id).to.match(/^[a-f0-9-]{36}$/);
        const retry = qs(shadow(qs(shadow(el), 'sync-message-delivery')), '.delivery-retry');
        retry.click();
        retry.click();
        await waitUntil(() => sends.length === 2 && !shadow(el).querySelector('sync-message-delivery'));
        expect(sends[1]).to.deep.equal(first);
        getPlatformBus().dispatch('sync/message/created', {...delivered, local_id: first.body.local_id});
        await elementUpdated(el);
        expect(shadow(el).querySelectorAll('.chat-item')).to.have.length(1);
        expect(editor._draft).to.equal('');
    });

    it('reads next_cursor for older history, preserves the anchor and stops at the last page', async () => {
        const bus = getPlatformBus();
        const first = message('Маша', 'Новое');
        await seedHistory(channelId, {items: [first], next_cursor: 'older', prev_cursor: 'newer', has_more: true});
        bus.dispatch('sync/call_ui/overlay_opened', {call_id: 'call', channel_id: channelId});
        bus.dispatch('sync/call_ui/overlay_chat_set', {open: true});
        const el = await overlay();
        const list = qs(shadow(el), '.chat-list');
        const requests: unknown[] = [];
        platformWs.request = async opts => {
            if (opts.type !== 'sync/messages/list_requested') throw new Error(opts.type);
            requests.push(opts.payload);
            return {
                items: [{...message('Ира', 'Старое'), sent_at: '2026-11-27T12:00:00Z'}, first],
                next_cursor: null, prev_cursor: 'newer', has_more: false,
            };
        };
        list.dispatchEvent(new Event('scroll'));
        await waitUntil(() => list.querySelectorAll('.chat-item').length === 2);
        list.dispatchEvent(new Event('scroll'));
        await elementUpdated(el);
        expect(requests).to.deep.equal([{channel_id: channelId, limit: 50, before: 'older'}]);
        expect([...list.querySelectorAll('.chat-text')].map(item => item.textContent)).to.deep.equal(['Старое', 'Новое']);
    });

    for (const width of [320, 1280]) {
        it(`asks once, defaults to refusal and supports the keyboard at ${width}px`, async () => {
            await setViewport({width, height: 640});
            const el = await overlay();
            const pending = el._requestApproval();
            expect(await el._requestApproval()).to.equal(false);
            await elementUpdated(el);
            const root = shadow(el);
            const dialog = qs(root, '[role="alertdialog"]');
            await settleAnimations(dialog);
            const deny = qs(dialog, 'button');
            expect(root.activeElement).to.equal(deny);
            expect(dialog.scrollWidth).to.equal(dialog.clientWidth);
            const bounds = dialog.getBoundingClientRect();
            expect(bounds.left).to.be.at.least(0);
            expect(bounds.right).to.be.at.most(width);
            expect(bounds.top).to.be.at.least(0);
            expect(bounds.bottom).to.be.at.most(640);
            for (const button of dialog.querySelectorAll('button')) {
                expect(button.getBoundingClientRect().height).to.be.at.least(44);
            }
            await shot(dialog, `/tmp/sync-consent-${width}.png`);
            deny.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
            expect(await pending).to.equal(false);
            await elementUpdated(el);
            expect(root.querySelector('[role="alertdialog"]')).to.equal(null);
            const next = el._requestApproval();
            await elementUpdated(el);
            qs(root, '.call-options .primary').click();
            expect(await next).to.equal(true);
        });
    }

    for (const width of [390, 1440]) {
        it(`separates incoming and outgoing bubbles at ${width}px`, async () => {
            await setViewport({ width, height: 844 });
            const bus = getPlatformBus();
            await seedHistory(channelId, {items: [
                {...message('Анна', 'Привет!'), message_id: 'a'},
                {...message('me', 'Привет!'), message_id: 'b'},
                {...message('Борис', 'x'.repeat(150)), message_id: 'c'},
            ]});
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
            const editor = shadow(qs(shadow(el), 'sync-message-composer'));
            for (const target of [qs(shadow(el), '.chat-close'), qs(editor, 'button.send'), qs(editor, 'button.tools')]) {
                const button = target.getBoundingClientRect();
                expect(Math.min(button.width, button.height)).to.be.at.least(44);
            }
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
