import { fixture, html, expect, elementUpdated, waitUntil } from '../helpers/render.js';
import { expectToolbarGeometry } from '../helpers/control-geometry.js';
import { ensureTokensLoaded, qs, qsa, shadow, type TestEl } from '../helpers/dom.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { getPlatformBus } from '@platform/lib/events/index.js';
import { PWA_EVENTS } from '@platform/lib/events/effects/pwa.effect.js';
import '@platform/lib/components/platform-audio-message-player.js';
import '@platform/lib/components/platform-deployment-version.js';
import '@platform/lib/components/platform-echarts-host.js';
import '@platform/lib/components/platform-mermaid-host.js';

describe('platform media-surfaces', function () {
    this.timeout(60000);
    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
    });

    it('aligns playback and both parts of the transcription action', async () => {
        const el = await fixture<TestEl>(html`
            <platform-audio-message-player src="about:blank#voice" duration-ms="10000"></platform-audio-message-player>
        `);
        const root = shadow(el);
        const play = qs(root, '.play-btn');
        const action = qs(root, '.price-action');
        expectToolbarGeometry([play, action]);
        const size = matchMedia('(pointer: coarse), (hover: none)').matches ? 48 : 32;
        for (const control of [play, qs(action, '.transcribe-btn'), qs(action, 'platform-price-chip')]) {
            const rect = control.getBoundingClientRect();
            expect(rect.height).to.equal(size);
            expect(rect.width).to.equal(size);
        }
        let requests = 0;
        el.addEventListener('request-transcription', () => { requests++; });
        const button = qs<HTMLButtonElement>(action, '.transcribe-btn');
        button.click();
        expect(requests).to.equal(1);
        el.setAttribute('transcription-status', 'processing');
        await elementUpdated(el);
        expect(button.disabled).to.equal(true);
        button.click();
        expect(requests).to.equal(1);
    });

    it('pauses the previous source and rejects its late completion and detached errors', async () => {
        const el = await fixture<TestEl>(html`<platform-audio-message-player src="about:blank#one"
            hide-transcription duration-ms="10000"></platform-audio-message-player>`);
        const root = shadow(el);
        const detachedAudio = qs<HTMLAudioElement>(root, 'audio');
        let fail!: (error: Error) => void;
        let paused = 0;
        detachedAudio.play = () => new Promise<void>((_, reject) => { fail = reject; });
        detachedAudio.pause = () => { paused++; };
        const pending = el._togglePlay();
        el.src = 'about:blank#two';
        await elementUpdated(el);
        expect(paused).to.equal(1);
        expect(qs(root, 'audio')).not.to.equal(detachedAudio);
        fail(new Error('obsolete play'));
        detachedAudio.dispatchEvent(new Event('error'));
        await pending;
        await elementUpdated(el);
        expect(qs(root, 'input[type="range"]').value).to.equal('0');
        expect(qsa(root, '.transcribe-btn')).to.be.empty;
        expect(root.textContent).not.to.include('obsolete play');
        expect(el._isPlaying).to.be.false;
    });

    it('shows the complete deployed version at narrow widths without hover', async () => {
        const version = 'build-'.repeat(10) + 'abc';
        const el = await fixture<TestEl>(html`<platform-deployment-version style="width:110px"></platform-deployment-version>`);
        getPlatformBus().dispatch(PWA_EVENTS.DEPLOYMENT_VERSION_LOADED, { version });
        await elementUpdated(el);
        expect(qs(shadow(el), '.line').textContent).to.equal(version);
        expect(el.scrollWidth).to.be.at.most(el.clientWidth);
    });

    it('recovers after a failed Mermaid render and exposes the current diagram', async () => {
        const el = await fixture<TestEl>(html`<platform-mermaid-host source="bad diagram"></platform-mermaid-host>`);
        const root = shadow(el);
        await waitUntil(() => !!root.querySelector('[role="alert"]'), 'invalid diagram', { timeout: 30000 });
        el.source = 'flowchart TD\n A[Start] --> B[End]';
        await waitUntil(() => !!root.querySelector('svg'), 'valid diagram', { timeout: 30000 });
        expect(qs(root, '[role="img"]').getAttribute('aria-label')).to.include('Start');
        expect(qsa(root, '[role="alert"]')).to.be.empty;
        expect(el.exportSvgMarkup()).to.include('End');
    });

    it('keeps a single visible chart with accessible data through resize, theme switch and reset', async () => {
        const option = (value: number) => ({
            animation: false, xAxis: { type: 'category', data: ['A'] }, yAxis: { type: 'value' },
            series: [{ name: 'Orders', type: 'bar', data: [value] }],
        });
        const el = await fixture<TestEl>(html`<platform-echarts-host compact .option=${option(25)}></platform-echarts-host>`);
        const root = shadow(el);
        const doc = document.documentElement;
        const original = doc.getAttribute('data-theme');
        try {
            await waitUntil(() => !!root.querySelector('canvas'), 'chart initialized', { timeout: 30000 });
            const initialCanvas = qs(root, 'canvas');
            el.style.width = '280px';
            doc.dataset.theme = original === 'light' ? 'dark' : 'light';
            el.option = option(42);
            await waitUntil(() => !initialCanvas.isConnected && !!root.querySelector('canvas'), 'chart rethemed');
            expect(qsa(root, 'canvas')).to.have.length(1);
            expect(qs(root, 'canvas').getBoundingClientRect().width).to.equal(280);
            expect(qs(root, '.chart').getAttribute('aria-label')).to.include('42');
            el.option = null;
            await elementUpdated(el);
            expect(qsa(root, 'canvas')).to.be.empty;
            el.option = option(7);
            await waitUntil(() => !!root.querySelector('canvas'), 'chart resumed');
            expect(el.exportPngDataUrl()).to.match(/^data:image\/png/);
        } finally {
            if (original === null) doc.removeAttribute('data-theme');
            else doc.setAttribute('data-theme', original);
        }
    });
});
