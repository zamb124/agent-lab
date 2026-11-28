/**
 * Подпись карточки метрики использует общий широкий трекинг.
 */

import { fixture, fixtureCleanup, html, expect, waitUntil } from '../helpers/render.js';
import { resetPlatformState, bootstrapTestBus } from '../helpers/reset.js';
import { executeServerCommand, setViewport } from '@web/test-runner-commands';
import { ensureTokensLoaded, type TestEl } from '../helpers/dom.js';
import '@platform/lib/components/layout/platform-island.js';
import '@platform/lib/components/platform-metric-card.js';

const SHOT = '/tmp/metric-card-label-tracking.png';

describe('metric card label tracking', function () {
    this.timeout(20_000);

    beforeEach(async () => {
        resetPlatformState();
        bootstrapTestBus();
        await ensureTokensLoaded();
        await setViewport({ width: 1100, height: 420 });
        document.body.style.margin = '0';
        document.body.style.background = 'var(--bg-primary)';
    });

    afterEach(() => {
        fixtureCleanup();
    });

    it('подписи метрик стоят на общем трекинге', async () => {
        const stage = await fixture<TestEl>(html`
            <div style="padding:var(--space-6);">
                <span id="probe" style="display:none;font-size:var(--text-xs);letter-spacing:var(--tracking-wide);"></span>
                <platform-island style="display:block;width:980px;">
                    <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--space-3);align-items:stretch;">
                        <platform-metric-card label="Domains" .value=${128} locale="en"></platform-metric-card>
                        <platform-metric-card label="Due for crawl" .value=${4} locale="en" tone="accent"></platform-metric-card>
                        <platform-metric-card label="URLs fetching" .value=${2} locale="en" tone="warn" refreshing></platform-metric-card>
                        <platform-metric-card label="URLs failed" .value=${1} locale="en" tone="danger"></platform-metric-card>
                    </div>
                </platform-island>
            </div>
        `);
        await waitUntil(() => {
            const card = document.querySelector('platform-metric-card');
            if (!(card instanceof HTMLElement) || card.shadowRoot === null) return false;
            const label = card.shadowRoot.querySelector('.label');
            return label instanceof HTMLElement && label.textContent === 'Domains';
        }, 'metric card ready', { timeout: 4000 });
        await waitUntil(() => {
            const card = document.querySelector('platform-metric-card');
            const number = card instanceof HTMLElement
                ? card.shadowRoot?.querySelector('platform-animated-number')
                : null;
            const numberText = number instanceof HTMLElement ? number.shadowRoot?.textContent ?? '' : '';
            return numberText.includes('128');
        }, 'metric value ready', { timeout: 4000 });

        const probe = document.querySelector('#probe');
        const card = document.querySelector('platform-metric-card');
        const label = card instanceof HTMLElement ? card.shadowRoot?.querySelector('.label') : null;
        if (!(probe instanceof HTMLElement) || !(label instanceof HTMLElement)) {
            throw new Error('metric label required');
        }
        expect(getComputedStyle(label).letterSpacing).to.equal(getComputedStyle(probe).letterSpacing);

        const island = stage.querySelector('platform-island');
        if (!(island instanceof HTMLElement)) throw new Error('metric island required');
        const box = island.getBoundingClientRect();
        await executeServerCommand('review-screenshot', {
            path: SHOT,
            x: box.x,
            y: box.y,
            width: box.width,
            height: box.height,
        });
    });
});
