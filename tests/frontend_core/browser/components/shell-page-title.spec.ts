/**
 * Заголовок 404 и 500 того же кегля, что page-header.
 */

import { titleMetrics, titleOf } from '../helpers/page-title.js';
import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/layout/page-header.js';
import '@platform/lib/components/platform-shell-page.js';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';

const SHOT = '/tmp/shell-page-title.png';
const TITLE = 'Страница не найдена';

describe('shell page title', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 2000, height: 800 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('404 и 500 стоят тем же заголовком, что и остров', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="display:flex;gap:var(--space-4);padding:var(--space-6);align-items:flex-start;">
                <platform-island style="display:block;flex:0 0 860px;height:220px;">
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
        const island = titleMetrics(titleOf('#island'));
        const missing = titleMetrics(titleOf('#missing'));
        const down = titleMetrics(titleOf('#down'));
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
