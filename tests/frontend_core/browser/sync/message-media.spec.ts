import {executeServerCommand, setViewport} from '@web/test-runner-commands';
import {fixture, fixtureCleanup, html, expect, elementUpdated, waitUntil} from '../helpers/render.js';
import {bootstrapLocalizedTestBus} from '../helpers/reset.js';
import {ensureTokensLoaded, q, qs, qsa, shadow, type TestEl} from '../helpers/dom.js';
import {chatUiResource} from '../../../../apps/sync/ui/events/resources/chat-ui.resource.js';
import {callAcceptOp, callUiResource} from '../../../../apps/sync/ui/events/resources/calls.resource.js';
import {
    messagesReactOp, messagesStoreSlice, messagesTranscribeAudioOp, messagesTranscribeCallOp, messagesTranscribeVideoOp,
} from '../../../../apps/sync/ui/events/resources/messages.resource.js';
import '../../../../apps/sync/ui/components/sync-message-bubble.js';

function photo(id: number, portrait = false) {
    const bounds = portrait ? 'width="120" height="180"' : 'width="180" height="120"';
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" ${bounds}><rect width="100%" height="100%"/></svg>`;
    return {type: 'file/image', data: {
        file_id: String(id), original_name: `${id}.jpg`, url: 'data:image/svg+xml,' + encodeURIComponent(svg),
    }};
}

function video(id: string) {
    const ext = document.createElement('video').canPlayType('video/mp4') ? 'mp4' : 'webm';
    return {type: 'file/video', data: {
        file_id: id, original_name: id, url: '/tests/core/files/fixtures/formats/receipt.' + ext,
    }};
}

const caption = {type: 'text/plain', data: {body: 'Завтрак'}};
const message = (contents: object[]) => ({
    message_id: 'm1', channel_id: 'c1', sender: {user_id: 'me'}, status: 'read',
    sent_at: '2026-10-12T10:06:00Z', contents,
});

async function bubble(contents: object[]) {
    const host = await fixture<TestEl>(html`
        <sync-message-bubble .message=${message(contents)} my-user-id="me"></sync-message-bubble>`);
    await elementUpdated(host);
    return host;
}

describe('Sync media bubbles', () => {
    beforeEach(async () => {
        await bootstrapLocalizedTestBus('sync', {factories: [
            chatUiResource, callAcceptOp, callUiResource, messagesStoreSlice, messagesReactOp,
            messagesTranscribeAudioOp, messagesTranscribeVideoOp, messagesTranscribeCallOp,
        ]});
        await ensureTokensLoaded();
        await setViewport({width: 390, height: 844});
    });
    afterEach(fixtureCleanup);

    it('keeps the thread action under attachments and the receipt inside the same message', async () => {
        const host = await bubble([]);
        for (const contents of [[photo(1)], [caption, photo(1), photo(2)]]) {
            host.message = {...message(contents), support_thread_id: 'ticket', support_state: 'open'};
            await elementUpdated(host);
            const surface = qs(shadow(host), '.bubble');
            const media = qs(surface, '.media');
            const status = qs(surface, '.tail-row .question-state');
            const footer = qs(surface, '.question-replies');
            expect(qsa(surface, '.meta')).to.have.length(1);
            expect(status.getBoundingClientRect().top).to.be.at.least(media.getBoundingClientRect().bottom);
            expect(footer.getBoundingClientRect().top).to.be.greaterThan(status.getBoundingClientRect().bottom);
            expect(footer.getBoundingClientRect().bottom).to.be.at.most(surface.getBoundingClientRect().bottom);
            expect(footer.scrollWidth).to.be.at.most(footer.clientWidth + 1);
        }
    });

    it('fills each row of 1–10 photos, keeps the order and places one receipt on the media', async () => {
        const host = await bubble([]);
        const root = shadow(host);
        for (let count = 1; count <= 10; count++) {
            host.message = message(Array.from({length: count}, (_, i) => photo(i, i % 2 === 1)));
            await elementUpdated(host);
            const album = qs(root, '.photos').getBoundingClientRect();
            const frame = qs(root, '.bubble').getBoundingClientRect();
            expect(album.width).to.be.closeTo(frame.width, 1);
            expect(album.height).to.be.closeTo(frame.height, 1);
            expect(frame.right).to.be.at.most(host.getBoundingClientRect().right + 1);
            const tiles = qsa(root, '.image-wrap');
            expect(tiles).to.have.length(count);
            const rows = new Map<number, number>();
            tiles.forEach((tile, index) => {
                expect(qs<HTMLImageElement>(tile, 'img').alt).to.equal(index + '.jpg');
                const rect = tile.getBoundingClientRect();
                expect(Math.min(rect.width, rect.height)).to.be.at.least(48);
                const previous = rows.get(rect.top);
                expect(rect.left).to.be.closeTo(previous === undefined ? album.left : previous + 2, 1);
                rows.set(rect.top, rect.right);
            });
            for (const right of rows.values()) expect(right).to.be.closeTo(album.right, 1);
            expect(qsa(root, '.meta')).to.have.length(1);
            const meta = qs(root, '.meta').getBoundingClientRect();
            expect(meta.bottom).to.be.lessThan(album.bottom);
            expect(meta.right).to.be.lessThan(album.right);
        }
    });

    it('puts a portrait beside two details with caption and receipt below', async () => {
        const host = await bubble([caption, photo(1, true), photo(2), photo(3)]);
        const root = shadow(host);
        await waitUntil(() => !!q(root, 'img[data-tall]'));
        const [left, top, bottom] = qsa(root, '.image-wrap');
        if (!left || !top || !bottom) throw new Error('Expected three photos');
        expect(left.getBoundingClientRect().bottom).to.be.closeTo(bottom.getBoundingClientRect().bottom, 0.1);
        expect(left.getBoundingClientRect().top).to.be.closeTo(top.getBoundingClientRect().top, 0.1);
        expect(top.offsetLeft).to.equal(bottom.offsetLeft);
        expect(qs(root, '.body').getBoundingClientRect().top).to.be.greaterThan(left.getBoundingClientRect().bottom);
        expect(qs(root, '.meta').getBoundingClientRect().top).to.be.greaterThan(left.getBoundingClientRect().bottom);
    });

    it('preserves interleaved text, reactions and mixed attachments', async () => {
        const host = await bubble([]);
        host.message = {...message([photo(1), caption, photo(2), video('tour')]), reactions: [{user_id: 'me', emoji: '🔥'}]};
        await elementUpdated(host);
        const root = shadow(host);
        expect(qsa(root, '.photos')).to.have.length(2);
        expect(q(root, '.photos + .body + .photos + sync-message-video')).not.to.equal(null);
        expect(qs(root, '.reaction').getBoundingClientRect().top)
            .to.be.greaterThan(qs(root, 'sync-message-video').getBoundingClientRect().bottom);
    });

    it('keeps a download action when a video cannot be decoded', async () => {
        const broken = video('missing');
        broken.data.url = 'data:video/mp4,broken';
        const host = await bubble([broken]);
        const root = shadow(qs(shadow(host), 'sync-message-video'));
        await waitUntil(() => !!q(root, '[role="status"]'));
        expect(q(root, '.play')).to.equal(null);
        expect(qs(root, 'a[download]').getAttribute('href')).to.equal(broken.data.url);
    });

    it('matches the dimensions of recording transcription and its price', async () => {
        const host = await bubble([{type: 'call/boundary', data: {
            call_id: 'call', phase: 'ended', has_recording: true,
        }}]);
        const root = shadow(host);
        const button = qs(root, '.call-boundary .transcribe-btn');
        const price = qs(root, '.call-boundary platform-price-chip');
        expect(button.offsetWidth).to.equal(button.offsetHeight);
        expect(price.offsetWidth).to.equal(button.offsetWidth);
        expect(price.offsetHeight).to.equal(button.offsetHeight);
    });

    it('starts in one tap, preserves the download target and restores the preview after playback', async () => {
        const clip = video('tour');
        const host = await bubble([clip, video('second')]);
        const root = shadow(host);
        const first = qs(root, 'sync-message-video');
        const player = shadow(first);
        const media = qs<HTMLVideoElement>(player, 'video');
        const download = qs<HTMLAnchorElement>(player, 'a[download]');
        expect(download.getAttribute('href')).to.equal(clip.data.url);
        expect(media.controls).to.equal(false);
        expect(media.playsInline).to.equal(true);
        const transcribe = qs(player, '.tools button');
        const price = qs(player, '.tools platform-price-chip');
        for (const control of [transcribe, price]) {
            expect(control.offsetWidth).to.equal(download.offsetWidth);
            expect(control.offsetHeight).to.equal(download.offsetHeight);
        }
        expect(transcribe.getAttribute('aria-label')).to.equal('Расшифровать');
        expect(getComputedStyle(transcribe).borderStartEndRadius).to.equal('0px');
        expect(getComputedStyle(transcribe).borderStartStartRadius).to.equal(getComputedStyle(download).borderStartStartRadius);
        expect(q(shadow(qs(root, 'sync-message-video + sync-message-video')), '.tools button')).to.equal(null);
        await waitUntil(() => !!q(player, '.stamp'), 'duration available');
        await executeServerCommand('activate-button', {
            name: 'Воспроизвести видео tour', touch: matchMedia('(pointer: coarse)').matches,
        });
        await waitUntil(() => media.controls && !media.paused, 'video playing inline');
        expect(q(player, '.play')).to.equal(null);
        media.pause();
        expect(getComputedStyle(qs(player, '.tools')).display).to.equal('none');
        await media.play();
        media.currentTime = media.duration;
        await waitUntil(() => !media.controls && !!q(player, '.play'), 'poster visible again');
        expect(getComputedStyle(qs(player, '.tools')).display).to.equal('flex');
    });
});
