import { fixture, html, expect, elementUpdated } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow, type TestEl } from '../helpers/dom.js';
import { bootstrapTestBus, resetPlatformState } from '../helpers/reset.js';
import '@platform/lib/components/platform-document-viewer-host.js';

describe('Document preview lifecycle', () => {
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    const mount = () => fixture<TestEl>(html`<platform-document-viewer-host style="width:280px;height:200px"></platform-document-viewer-host>`);
    async function show(host: TestEl, handler: string, payload: Record<string, unknown>) {
        host.openConfig = { handler, [handler]: payload, original_name:'A'.repeat(128) };
        await elementUpdated(host);
        expect(shadow(host).childElementCount).to.equal(1);
        return qs(shadow(host), `platform-document-${handler}-viewer`);
    }

    it('retries the next image and ignores a late error from the previous URL', async () => {
        const host = await mount();
        const url = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==';
        const root = shadow(await show(host, 'image', {stream_url:url}));
        const previousImage = qs(root, 'img');
        previousImage.dispatchEvent(new Event('error'));
        await elementUpdated(host);
        expect(root.querySelector('img')).to.equal(null);
        await show(host, 'image', {stream_url:url+'#next'});
        const current = qs(root, 'img');
        expect(current).not.to.equal(previousImage);
        expect(current.getAttribute('alt')).to.equal('A'.repeat(128));
        previousImage.dispatchEvent(new Event('error'));
        await elementUpdated(host);
        expect(qs(root, 'img')).to.equal(current);
    });

    it('pauses media when minimized or dismissed and never starts playback on restore', async () => {
        const host = await mount();
        const media = await show(host, 'media', {kind:'video', stream_url:'data:video/mp4,'});
        const video = qs<HTMLVideoElement>(shadow(media), 'video');
        let pauses = 0;
        let starts = 0;
        video.pause = () => { pauses++; };
        video.play = async () => { starts++; };
        expect(video.playsInline).to.equal(true);
        expect(video.getAttribute('aria-label')).to.equal('A'.repeat(128));
        host.suspended = true;
        await elementUpdated(host);
        expect(pauses).to.equal(1);
        video.dispatchEvent(new Event('play'));
        expect(pauses).to.equal(2);
        host.suspended = false;
        await elementUpdated(host);
        expect(qs(shadow(media), 'video')).to.equal(video);
        expect(starts).to.equal(0);
        await show(host, 'binary', {download_url:'/example'});
        expect(pauses).to.equal(3);
        expect(video.isConnected).to.be.false;
    });

    it('keeps a long name inside the host and clears the download link when access disappears', async () => {
        const host = await mount();
        const viewer = await show(host, 'binary', {download_url:'/example', file_size:1024});
        const link = qs<HTMLAnchorElement>(shadow(viewer), 'a');
        expect(link.getAttribute('href')).to.equal('/example');
        expect(link.download).to.equal('A'.repeat(128));
        expect(link.classList.contains('btn')).to.be.true;
        expect(viewer.scrollWidth).to.be.at.most(viewer.clientWidth);
        await show(host, 'binary', {});
        expect(link.isConnected).to.be.false;
        expect(shadow(viewer).querySelector('a')).to.equal(null);
        host.openConfig = null;
        await elementUpdated(host);
        expect(viewer.isConnected).to.be.false;
    });
});
