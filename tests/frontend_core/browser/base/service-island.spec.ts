import { setViewport } from '@web/test-runner-commands';
import { PlatformApp } from '@platform/lib/base/PlatformApp.js';
import '@platform/lib/components/layout/platform-service-sidebar.js';
import '@platform/lib/components/layout/page-header.js';
import { elementUpdated, expect, fixture, fixtureCleanup, html } from '../helpers/render.js';
import { ensureTokensLoaded, qs, shadow } from '../helpers/dom.js';
import { shot } from '../helpers/screenshot.js';
import { mockApiFetch } from '../helpers/fake-fetch.js';
import { resetPlatformState } from '../helpers/reset.js';

class IslandApp extends PlatformApp {
    static defaultI18nNamespace = 'platform';
    override getBaseUrl() { return '/frontend'; }
    override rendersUnauthenticated() { return true; }
    override shouldRequestUserLoadOnConnect() { return false; }
    override render() {
        return this.renderIsland(html`<page-header title="Flows"></page-header>`, {
            sidebar: html`<platform-service-sidebar logo-text="Flows" .collapsed=${false}></platform-service-sidebar>`,
            padding: this.hasAttribute('canvas') ? 'none' : 'md',
            contentNoScroll: this.hasAttribute('canvas'),
        });
    }
}
customElements.define('test-island-app', IslandApp);

describe('PlatformApp service island', () => {
    const original = document.documentElement.getAttribute('data-theme');
    const viewport = { width: innerWidth, height: innerHeight };

    let restoreFetch: () => void;
    beforeEach(async () => {
        resetPlatformState();
        await ensureTokensLoaded();
        restoreFetch = mockApiFetch(async () => Response.json({ authenticated: false, providers: [], enabled: false }));
        await setViewport({ width: 1440, height: 1024 });
    });

    afterEach(async () => {
        fixtureCleanup();
        restoreFetch();
        if (original === null) document.documentElement.removeAttribute('data-theme');
        else document.documentElement.setAttribute('data-theme', original);
        await setViewport(viewport);
    });

    it('keeps the shell fixed across theme and scroll modes, then goes edge to edge on mobile', async () => {
        const app = await fixture<IslandApp>(html`<test-island-app></test-island-app>`);
        const root = shadow(app);
        const island = qs(root, 'platform-island');
        const sidebar = qs(root, '.sidebar');
        const surface = qs(shadow(island), '.island-surface');
        const content = qs(shadow(island), '.island-content');
        const frame = qs(shadow(island), '.island');
        const title = qs(shadow(qs(root, 'page-header')), 'h1');
        const palette = new Set<string>();
        const bounds = () => {
            const box = island.getBoundingClientRect();
            const outer = app.getBoundingClientRect();
            return [box.left - outer.left, box.top - outer.top, outer.right - box.right, outer.bottom - box.bottom];
        };
        for (const theme of ['dark', 'light', 'dark']) {
            document.documentElement.dataset.theme = theme;
            expect(bounds()).to.deep.equal([336, 16, 16, 16]);
            expect(getComputedStyle(surface).borderRadius).to.equal('24px');
            const color = getComputedStyle(surface).backgroundColor;
            const edge = getComputedStyle(frame, '::after');
            expect(edge.boxShadow).to.contain('inset');
            expect(Number(edge.zIndex)).to.be.greaterThan(Number(getComputedStyle(content).zIndex));
            expect(edge.pointerEvents).to.equal('none');
            const workspace = getComputedStyle(app);
            expect(workspace.backgroundImage).to.equal('none');
            expect(workspace.backgroundColor).to.equal(getComputedStyle(sidebar).backgroundColor);
            expect(workspace.backgroundColor).not.to.equal(color);
            expect(getComputedStyle(frame).boxShadow).not.to.equal('none');
            if (!palette.has(color)) await shot(app, `/tmp/service-island-${theme}.png`);
            palette.add(color);
            expect(color).to.equal(theme === 'dark' ? 'rgb(35, 37, 43)' : 'rgb(255, 255, 255)');
            expect(title.getBoundingClientRect().left - island.getBoundingClientRect().left).to.equal(24);
        }
        expect(palette.size).to.equal(2);
        app.setAttribute('canvas', '');
        app.requestUpdate();
        await elementUpdated(app);
        await elementUpdated(island);
        expect(bounds()).to.deep.equal([336, 16, 16, 16]);
        expect(getComputedStyle(content).padding).to.equal('0px');
        expect(getComputedStyle(content).overflowY).to.equal('hidden');
        await setViewport({ width: 390, height: 844 });
        expect(bounds()).to.deep.equal([0, 0, 0, 0]);
        expect(getComputedStyle(surface).borderRadius).to.equal('0px');
        expect(getComputedStyle(frame, '::after').boxShadow).to.equal('none');
        expect(getComputedStyle(surface).backgroundColor).to.equal(getComputedStyle(app).backgroundColor);
    });
});
