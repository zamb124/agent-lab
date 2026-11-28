/**
 * Подпись полноэкранного спиннера использует общие токены текста.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/platform-spinner.js';

const SHOT = '/tmp/spinner-label-tracking.png';

describe('spinner label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 720, height: 520 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('подпись спиннера стоит на общих токенах', async () => {
        const stage = await fixture<TestEl>(html`
            <div>
                <span id="probe" style="display:none;font-size:var(--text-sm);font-weight:var(--font-medium);letter-spacing:var(--tracking-wide);"></span>
                <span id="gap" style="display:block;margin-top:var(--space-4);"></span>
                <platform-spinner fullscreen text="Загружаем…"></platform-spinner>
            </div>
        `);
        await waitUntil(() => {
            const spinner = document.querySelector('platform-spinner');
            const text = spinner instanceof HTMLElement ? spinner.shadowRoot?.textContent ?? '' : '';
            return text.includes('Загружаем…');
        }, 'spinner ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const gap = document.querySelector('#gap');
        const spinner = document.querySelector('platform-spinner');
        const caption = spinner instanceof HTMLElement ? spinner.shadowRoot?.querySelector('.spinner-text') : null;
        if (!(probe instanceof HTMLElement) || !(gap instanceof HTMLElement) || !(caption instanceof HTMLElement)) {
            throw new Error('spinner caption required');
        }
        const captionStyle = getComputedStyle(caption);
        const probeStyle = getComputedStyle(probe);
        expect(captionStyle.letterSpacing).to.equal(probeStyle.letterSpacing);
        expect(captionStyle.fontSize).to.equal(probeStyle.fontSize);
        expect(captionStyle.fontWeight).to.equal(probeStyle.fontWeight);
        expect(captionStyle.marginTop).to.equal(getComputedStyle(gap).marginTop);

        const host = stage.querySelector('platform-spinner');
        if (!(host instanceof HTMLElement)) throw new Error('spinner host required');
        const box = host.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
