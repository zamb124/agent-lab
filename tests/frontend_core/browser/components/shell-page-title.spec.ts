/**
 * Заголовок 404 и 500 того же кегля, что page-header.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-shell-page.js';
import { type TestEl } from '../helpers/dom.js';

const TOKENS_HREF = '/core/frontend/static/assets/css/tokens.css';
const SHOT = '/tmp/shell-page-title.png';
const TITLE = 'Страница не найдена';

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

function titleOf(selector: string): HTMLElement {
    const host = document.querySelector(selector);
    if (!(host instanceof HTMLElement) || host.shadowRoot === null) {
        throw new Error(`${selector} required`);
    }
    const title = host.shadowRoot.querySelector('.title');
    if (!(title instanceof HTMLElement)) throw new Error(`${selector} title required`);
    return title;
}

function metrics(node: HTMLElement) {
    const style = getComputedStyle(node);
    return { size: style.fontSize, weight: style.fontWeight, tracking: style.letterSpacing };
}

describe('shell page title', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await loadTokens();
        await setViewport({ width: 1600, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('404 и 500 стоят тем же заголовком, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island style="display:block;width:420px;height:220px;">
                    <page-header id="island" title=${TITLE} subtitle="Остров"></page-header>
                </platform-island>
                <platform-shell-page id="missing" style="min-height:0;height:auto;width:440px;padding:0;background:transparent;"></platform-shell-page>
                <platform-shell-page id="down" kind="server-error" style="min-height:0;height:auto;width:440px;padding:0;background:transparent;"></platform-shell-page>
            </div>
        `);
        await waitUntil(
            () => titleOf('#island').textContent === TITLE
                && titleOf('#missing').textContent === TITLE
                && titleOf('#down').textContent === 'Сервис временно недоступен',
            'titles ready',
            { timeout: 4000 },
        );
        const island = metrics(titleOf('#island'));
        const missing = metrics(titleOf('#missing'));
        const down = metrics(titleOf('#down'));
        expect(missing.size).to.equal(island.size);
        expect(down.size).to.equal(island.size);
        expect(missing.weight).to.equal(island.weight);
        expect(down.weight).to.equal(island.weight);
        expect(missing.tracking).to.equal(island.tracking);
        expect(down.tracking).to.equal(island.tracking);

        const box = stage.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
